"""Worker isolado: protocolo JSON por linhas, sem dependências do projeto."""
import json
import os
import sys

MAX = 16384


def enviar(obj):
    linha = json.dumps(obj, ensure_ascii=True, separators=(',', ':'))
    if len(linha) > MAX:
        raise ValueError('mensagem grande')
    print(linha, flush=True)


def receber():
    linha = sys.stdin.buffer.readline(MAX + 1)
    if not linha or len(linha) > MAX or not linha.endswith(b'\n'):
        raise ValueError('protocolo')
    return json.loads(linha)


def permitidas(o):
    if not o['contexto']:
        return ['ler']
    if not o['proposta'] or o['contexto_alterado']:
        return ['planejar']
    if not o['validacao']:
        return ['validar']
    if o['aprovado']:
        return ['entregar']
    a = []
    if o['pode_reajustar']:
        a.append('reajustar')
    if o['pode_reduzir']:
        a.append('reduzir')
    return a or ['encerrar']


def main():
    os.chdir('/work')
    inicio = receber()
    if inicio != {'tipo': 'inicio'}:
        raise ValueError('inicio')
    enviar({'tipo': 'pronto'})
    with open('journal.jsonl', 'x', encoding='utf-8') as journal:
        for passo in range(1, 33):
            o = receber()
            if o.get('tipo') != 'observacao':
                raise ValueError('observacao')
            opcoes = permitidas(o)
            enviar({'tipo': 'escolher', 'permitidas': opcoes, 'padrao': opcoes[0]})
            escolha = receber()
            if escolha.get('tipo') != 'escolha' or escolha.get('acao') not in opcoes:
                raise ValueError('escolha')
            acao = escolha['acao']
            enviar({'tipo': 'executar', 'acao': acao})
            resultado = receber()
            if resultado.get('tipo') != 'resultado':
                raise ValueError('resultado')
            journal.write(json.dumps({'passo': passo, 'acao': acao, 'evento': resultado['evento']}) + '\n')
            journal.flush()
            if acao in ('entregar', 'encerrar'):
                with open('artifact.json', 'x', encoding='utf-8') as artifact:
                    json.dump({'passos': passo, 'final': acao}, artifact)
                enviar({'tipo': 'fim'})
                return
    enviar({'tipo': 'limite'})


if __name__ == '__main__':
    main()
