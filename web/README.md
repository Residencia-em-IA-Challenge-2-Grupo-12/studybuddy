# web (frontend - Next.js)

Next.js 15 (App Router), React 19 e TypeScript. Organizado por módulos em `src/modules/<modulo>/`
(`components`, `service.ts`, `types.ts`); rotas em `src/app/`; utilitários em `src/lib/`.

## Rodar
```
npm ci
npm run dev        # http://localhost:3000
```

Scripts de `package.json`: `dev`, `build`, `start`. Não há script de typecheck; o CI roda `npx tsc --noEmit`
e `npm run build` (Node 22).

## Variáveis (`.env.example`)
| Variável | Padrão | Efeito |
| :-- | :-- | :-- |
| `NEXT_PUBLIC_API_MODE` | `mock` | `mock` responde com fixtures locais; `real` chama a API FastAPI |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | endereço da API no modo `real` |

Para usar o backend, copie `.env.example` para `.env.local` e troque o modo para `real`.

## Modo mock e modo real
O modo mock é o padrão: o app é navegável sem backend. As fixtures vêm de `src/mocks`
(`localStorage["studybuddy.cenario"]` escolhe o plano e os bloqueios simulados).

Só o assistente (`/`) funciona nos dois modos, via `POST /assistente/perguntar`. As chamadas `/fluxo/*`
(onboarding, check-in, materiais, plano) e `/multimodal/*` (upload) **não existem no backend**: no modo
`real` essas telas falham, e só respondem em `mock`.

## Rotas
| Rota | Tela |
| :-- | :-- |
| `/` | assistente de perguntas (RAG) |
| `/onboarding` | cronotipo, sono, refeições, agenda (simulada) |
| `/check-in` | escalas de 1 a 5 e horas dormidas |
| `/materiais` | cadastro de materiais |
| `/plano` | grade semanal, mensagem do mentor, confirmar |
| `/upload` | envio de PDF ou imagem de material |

## Mocks
As fixtures de `src/mocks` são cópias das de `api/tests/fixtures` e `pesquisa/fixtures/communication`.
```
node scripts/sincronizar-mocks.mjs           # copia e gera o índice
node scripts/sincronizar-mocks.mjs --check   # sai com 1 se houver divergência
python scripts/validar-mocks.py              # valida os mocks contra os contratos pydantic (precisa do venv do api/)
```
