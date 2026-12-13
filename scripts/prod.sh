#!/usr/bin/env bash
# Produção local do MVP (épico #243): sobe, migra, faz backup e restaura. Veja compose.prod.yml.
#
#   scripts/prod.sh subir [rapido|fixo|funnel|local]   banco, migrações, senhas, API, web, Caddy e túnel
#                                         (padrão: rapido; local não abre túnel, só http://127.0.0.1:8080)
#   scripts/prod.sh url                   endereço público do túnel rápido ou do Funnel
#   scripts/prod.sh status | logs [serviço] | descer
#   scripts/prod.sh copiar-base           copia a base científica (schema rag) do banco de dev para o de produção
#   scripts/prod.sh senhas                aplica as senhas do .env.prod aos papéis do Postgres
#   scripts/prod.sh backup                pg_dump cifrado em BACKUP_DIR, mantendo os BACKUP_MANTER mais novos
#   scripts/prod.sh restaurar ARQUIVO [banco]   restaura num banco separado (padrão: studybuddy_restaurado)
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ"
ENV_PROD="$RAIZ/.env.prod"

falhar() { echo "erro: $*" >&2; exit 1; }

command -v gpg >/dev/null || [[ "${1:-}" != backup && "${1:-}" != restaurar ]] \
  || falhar "instale o gpg (macOS: brew install gnupg; Linux: apt install gnupg)"
[[ -f "$ENV_PROD" ]] || falhar "falta o .env.prod (copie de .env.prod.example e preencha)"
set -a
# shellcheck disable=SC1090
source "$ENV_PROD"
set +a

PROJETO=studybuddy-prod
dc() { docker compose -p "$PROJETO" --env-file "$ENV_PROD" -f docker-compose.yml -f compose.prod.yml "$@"; }
psql_su() { dc exec -T -e PGOPTIONS=-cclient_min_messages=warning db psql -U studybuddy -v ON_ERROR_STOP=1 -q "$@"; }

perfil_tunel() {
  case "${1:-rapido}" in
    rapido) echo "tunel-rapido" ;;
    local) echo "" ;;
    funnel) [[ -n "${TS_AUTHKEY:-}" ]] || falhar "Tailscale Funnel exige TS_AUTHKEY no .env.prod"; echo "funnel" ;;
    fixo) [[ -n "${TUNNEL_TOKEN:-}" ]] || falhar "túnel fixo exige TUNNEL_TOKEN no .env.prod"; echo "tunel" ;;
    *) falhar "túnel desconhecido: $1 (use rapido, fixo, funnel ou local)" ;;
  esac
}

migrar() {
  local pasta f
  for pasta in bronze rag app auditoria; do
    for f in scripts/sql/"$pasta"/*.sql; do
      echo "aplicando $f"
      psql_su -d studybuddy < "$f"
    done
  done
}

copiar_base() {
  # Só o schema rag (artigos e embeddings publicados); contas e dados de estudantes de dev não vão junto
  docker inspect studybuddy-db >/dev/null 2>&1 || falhar "suba o banco de dev antes (make db)"
  docker exec studybuddy-db pg_dump -U studybuddy -Fc -n rag studybuddy \
    | dc exec -T db pg_restore -U studybuddy -d studybuddy --clean --if-exists --no-owner --role=studybuddy
  psql_su -d studybuddy -At -c "SELECT 'trechos na base: ' || count(*) FROM rag.chunks"
}

senhas() {
  [[ -n "${POSTGRES_SENHA:-}" && -n "${APP_DB_SENHA:-}" ]] || falhar "defina POSTGRES_SENHA e APP_DB_SENHA"
  # As senhas vão por variável do psql, lidas da entrada padrão: não aparecem na lista de processos
  psql_su -d studybuddy -v su="$POSTGRES_SENHA" -v app="$APP_DB_SENHA" <<'SQL'
ALTER ROLE studybuddy PASSWORD :'su';
ALTER ROLE studybuddy_app PASSWORD :'app';
SQL
  echo "senhas aplicadas"
}

subir() {
  local perfil
  perfil="$(perfil_tunel "${1:-rapido}")"
  dc up -d --wait db
  migrar
  senhas
  dc up -d --build --wait api web caddy
  [[ -n "$perfil" ]] && dc --profile "$perfil" up -d "$perfil"
  echo "no ar em http://127.0.0.1:${CADDY_PORTA:-8080} (local)"
  [[ "$perfil" == "tunel-rapido" || "$perfil" == "funnel" ]] && { sleep 5; url; }
  return 0
}

url() {
  local endereco
  if docker inspect -f '{{.Config.Image}}' studybuddy-prod-tunel 2>/dev/null | grep -q tailscale; then
    endereco="$(docker exec studybuddy-prod-tunel tailscale status --json 2>/dev/null \
      | python3 -c 'import sys,json; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
    [[ -n "$endereco" ]] || falhar "o Tailscale ainda não entrou na tailnet; veja scripts/prod.sh logs funnel"
    echo "https://$endereco"
    [[ "${URL_PUBLICA:-}" == "https://$endereco" ]] || echo "aviso: ponha URL_PUBLICA=https://$endereco no .env.prod e rode subir de novo" >&2
    return 0
  fi
  endereco="$(docker logs studybuddy-prod-tunel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)"
  [[ -n "$endereco" ]] || falhar "endereço ainda não apareceu; tente de novo em alguns segundos"
  echo "$endereco"
}

backup() {
  [[ -n "${BACKUP_DIR:-}" && -n "${BACKUP_SENHA:-}" ]] || falhar "defina BACKUP_DIR e BACKUP_SENHA"
  mkdir -p "$BACKUP_DIR"
  local destino parcial
  destino="$BACKUP_DIR/studybuddy-$(date +%Y%m%d-%H%M%S).dump.gpg"
  parcial="$destino.parcial"
  umask 077
  dc exec -T db pg_dump -U studybuddy -Fc studybuddy \
    | gpg --batch --yes --quiet --symmetric --cipher-algo AES256 --pinentry-mode loopback \
          --passphrase-fd 3 -o "$parcial" 3<<<"$BACKUP_SENHA"
  mv "$parcial" "$destino"
  echo "backup: $destino ($(du -h "$destino" | cut -f1))"
  # Mantém só os mais novos (laço em vez de `xargs -r`, que o macOS não tem)
  ls -1t "$BACKUP_DIR"/studybuddy-*.dump.gpg | tail -n +"$(( ${BACKUP_MANTER:-14} + 1 ))" | while IFS= read -r antigo; do
    rm -f "$antigo"
  done
}

restaurar() {
  local arquivo="${1:-}" banco="${2:-studybuddy_restaurado}" inicio
  [[ -f "$arquivo" ]] || falhar "informe o arquivo .dump.gpg"
  [[ -n "${BACKUP_SENHA:-}" ]] || falhar "defina BACKUP_SENHA"
  [[ "$banco" =~ ^[a-z_][a-z0-9_]*$ ]] || falhar "nome de banco inválido: $banco"
  if [[ "$banco" == "studybuddy" ]]; then
    read -r -p "Isto apaga o banco em uso e põe o backup no lugar. Pare a API antes. Digite 'restaurar': " ok
    [[ "$ok" == "restaurar" ]] || falhar "cancelado"
  fi
  inicio=$(date +%s)
  psql_su -d postgres -c "DROP DATABASE IF EXISTS $banco WITH (FORCE)" -c "CREATE DATABASE $banco"
  gpg --batch --quiet --decrypt --pinentry-mode loopback --passphrase-fd 3 "$arquivo" 3<<<"$BACKUP_SENHA" \
    | dc exec -T db pg_restore -U studybuddy -d "$banco" --no-owner --role=studybuddy --exit-on-error
  echo "restaurado em '$banco' em $(( $(date +%s) - inicio )) s"
  psql_su -d "$banco" -At -c "SELECT 'contas: ' || count(*) FROM app.contas" 2>/dev/null || true
}

comando="${1:-}"; shift || true
case "$comando" in
  subir) subir "$@" ;;
  url) url ;;
  status) dc ps ;;
  logs) dc logs -f --tail 100 "$@" ;;
  descer) dc --profile tunel --profile tunel-rapido --profile funnel down ;;
  migrar) migrar ;;
  copiar-base) copiar_base ;;
  senhas) senhas ;;
  backup) backup ;;
  restaurar) restaurar "$@" ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
