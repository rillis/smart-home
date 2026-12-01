"""Atalhos: um botão que liga, desliga ou alterna um grupo de botões de uma vez.

O grupo é definido por uma regra e resolvido na hora de executar, então dispositivos
novos entram sozinhos em regras como "todas as luzes":

- modo "regra": todos os botões, filtrados por tipo (luz, LED...) e/ou por dispositivo
  (cômodo); lista vazia quer dizer "todos". Depois tira os da lista "exceto".
- modo "selecao": exatamente os botões escolhidos um por um.

Botões são identificados como "<id do dispositivo>|<dp>".
"""
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor

from .nuvem import TIPOS, tipo_padrao

log = logging.getLogger(__name__)

ACOES = ('ligar', 'desligar', 'alternar')
MODOS = ('regra', 'selecao')


class AtalhoInvalido(ValueError):
    pass


def _lista_str(valor, campo):
    if valor is None:
        return []
    if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
        raise AtalhoInvalido(f'{campo} deve ser uma lista de textos')
    return list(dict.fromkeys(valor))  # sem repetidos, na ordem


def normalizar_regra(dados):
    """Só a parte de "quais botões" (modo, tipos, dispositivos, exceto, botoes). Levanta AtalhoInvalido."""
    modo = dados.get('modo', 'regra')
    if modo not in MODOS:
        raise AtalhoInvalido('modo deve ser regra ou selecao')
    tipos = _lista_str(dados.get('tipos'), 'tipos')
    if any(t not in TIPOS for t in tipos):
        raise AtalhoInvalido(f'tipos aceitos: {", ".join(TIPOS)}')
    return {
        'modo': modo,
        'tipos': tipos,
        'dispositivos': _lista_str(dados.get('dispositivos'), 'dispositivos'),
        'exceto': _lista_str(dados.get('exceto'), 'exceto'),
        'botoes': _lista_str(dados.get('botoes'), 'botoes'),
    }


def validar(dados, store):
    """Normaliza um atalho completo vindo da API. Levanta AtalhoInvalido."""
    nome = str(dados.get('nome') or '').strip()[:40]
    if not nome:
        raise AtalhoInvalido('dê um nome ao atalho')
    acao = dados.get('acao')
    if acao not in ACOES:
        raise AtalhoInvalido(f'acao deve ser {", ".join(ACOES)}')
    atalho = {
        'id': dados.get('id') or uuid.uuid4().hex[:8],
        'nome': nome,
        'icone': str(dados.get('icone') or '').strip()[:4],
        'acao': acao,
        **normalizar_regra(dados),
    }
    if atalho['modo'] == 'selecao' and not atalho['botoes']:
        raise AtalhoInvalido('escolha pelo menos um botão')
    if not resolver(atalho, store):
        raise AtalhoInvalido('a regra não pega nenhum botão')
    return atalho


def todos_os_botoes(store):
    """[(dev_id, dp, tipo)] de todos os botões conhecidos."""
    saida = []
    for dev_id, dev in store.dispositivos().items():
        for c in dev.get('canais', []):
            saida.append((dev_id, c['dp'], c.get('tipo') or tipo_padrao(dev.get('categoria'))))
    return saida


def resolver(atalho, store):
    """Lista de "dev|dp" que o atalho pega agora, na ordem dos dispositivos."""
    botoes = todos_os_botoes(store)
    chaves = [f'{d}|{dp}' for d, dp, _ in botoes]
    if atalho.get('modo') == 'selecao':
        escolhidos = set(atalho.get('botoes') or [])
        return [k for k in chaves if k in escolhidos]
    tipos = set(atalho.get('tipos') or [])
    devs = set(atalho.get('dispositivos') or [])
    exceto = set(atalho.get('exceto') or [])
    return [f'{d}|{dp}' for d, dp, tipo in botoes
            if (not tipos or tipo in tipos) and (not devs or d in devs) and f'{d}|{dp}' not in exceto]


def executar(atalho, store, controle, monitor=None):
    """Executa o atalho. Devolve {'acao', 'alvos', 'ok', 'falhas': [{botao, erro}]}."""
    alvos = resolver(atalho, store)
    acao = atalho['acao']
    if acao == 'alternar':
        # liga tudo se estiver tudo desligado; se houver algum ligado, desliga tudo
        estados = monitor.estados(list({k.split('|')[0] for k in alvos})) if monitor else {}
        algum_ligado = any((estados.get(k.split('|')[0]) or {}).get('canais', {}).get(k.split('|')[1]) is True
                           for k in alvos)
        ligar = not algum_ligado
    else:
        ligar = acao == 'ligar'

    por_dev = {}
    for k in alvos:
        dev_id, dp = k.split('|', 1)
        por_dev.setdefault(dev_id, []).append(dp)

    def um_dispositivo(item):
        dev_id, dps = item
        falhas, ok = [], 0
        for n, dp in enumerate(dps):  # botões do mesmo dispositivo vão em sequência, pela mesma conexão
            try:
                leitura = controle.definir(dev_id, dp, ligar)
            except Exception as e:
                erro = str(e) or e.__class__.__name__
                if monitor:
                    monitor.apos_falha(dev_id, erro)
                # dispositivo fora do ar: não insiste nos outros botões dele
                falhas = [{'botao': f'{dev_id}|{x}', 'erro': erro} for x in dps[n:]]
                break
            if monitor:
                monitor.apos_comando(dev_id, leitura)
            ok += 1
        return ok, falhas

    ok, falhas = 0, []
    if por_dev:
        # dispositivos diferentes em paralelo; cada um tem a sua conexão
        with ThreadPoolExecutor(max_workers=min(8, len(por_dev))) as ex:
            for o, f in ex.map(um_dispositivo, por_dev.items()):
                ok += o
                falhas += f
    log.warning('atalho %s (%s): %s ok, %s falhas', atalho.get('nome'), 'ligar' if ligar else 'desligar', ok, len(falhas))
    return {'acao': 'ligar' if ligar else 'desligar', 'alvos': len(alvos), 'ok': ok, 'falhas': falhas}
