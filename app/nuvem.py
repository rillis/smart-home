"""Sincronização com a nuvem da Tuya: lista de dispositivos, chaves locais e quais DPs são botões."""
import logging
import re

import tinytuya

log = logging.getLogger(__name__)

# DPs booleanos que ligam/desligam carga (interruptor de N botões, tomada, lâmpada)
CODIGO_CANAL = re.compile(r'^(switch(_\d+)?|switch_led(_\d+)?)$')


# o que cada botão controla; usado nos ícones, nos atalhos por tipo e como nome quando o botão não tem um
NOMES_TIPO = {'luz': 'Luz', 'led': 'LED', 'tomada': 'Tomada', 'ventilador': 'Ventilador', 'outro': 'Outro'}
TIPOS = tuple(NOMES_TIPO)
# tipo inicial pela categoria da Tuya: tomadas (cz, pc) e o resto como luz
TIPO_POR_CATEGORIA = {'cz': 'tomada', 'pc': 'tomada'}


# medições de tomadas com leitura de consumo: código da Tuya -> nome usado no painel
MEDIDAS = {'cur_power': 'potencia', 'cur_current': 'corrente', 'cur_voltage': 'tensao'}


def _medidas(mapa):
    """{'potencia': {'dp': '19', 'escala': 1, 'unidade': 'W'}, ...} para os DPs de medição que o aparelho tem."""
    saida = {}
    for dp, info in mapa.items():
        nome = MEDIDAS.get(info.get('code'))
        if not nome:
            continue
        valores = info.get('values') if isinstance(info.get('values'), dict) else {}
        saida[nome] = {'dp': str(dp), 'escala': int(valores.get('scale') or 0), 'unidade': valores.get('unit') or ''}
    return saida


class ErroNuvem(Exception):
    pass


def tipo_padrao(categoria):
    return TIPO_POR_CATEGORIA.get(categoria, 'luz')


def _canais(mapa, anteriores, categoria=''):
    antes = {c['dp']: c for c in anteriores or []}
    canais = []
    for dp, info in sorted(mapa.items(), key=lambda kv: int(kv[0])):
        codigo = info.get('code', '')
        if info.get('type') != 'Boolean' or not CODIGO_CANAL.match(codigo):
            continue
        anterior = antes.get(str(dp), {})
        canais.append({
            'dp': str(dp),
            'codigo': codigo,
            'nome': anterior.get('nome', ''),  # vazio: o painel mostra o nome do tipo
            'tipo': anterior.get('tipo') or tipo_padrao(categoria),
        })
    return canais


def cliente(config):
    if not config.nuvem_configurada:
        raise ErroNuvem('TUYA_ACCESS_ID e TUYA_ACCESS_SECRET não estão no .env')
    c = tinytuya.Cloud(apiRegion=config.tuya_regiao, apiKey=config.tuya_access_id,
                       apiSecret=config.tuya_access_secret)
    if getattr(c, 'error', None):
        raise ErroNuvem(f'falha ao autenticar na nuvem: {c.error}')
    return c


def sincronizar(store, config, nuvem=None):
    """Busca os dispositivos da conta e atualiza data/dispositivos.json.

    Mantém o que é local (IP, versão, apelidos dos botões) e remove o que saiu da conta.
    """
    nuvem = nuvem or cliente(config)
    lista = nuvem.getdevices(verbose=False)
    if not isinstance(lista, list):
        raise ErroNuvem(f'resposta inesperada da nuvem: {lista}')

    atuais = store.dispositivos()
    novos = {}
    resumo = {'novos': [], 'atualizados': [], 'removidos': [], 'ignorados': []}
    for d in lista:
        dev_id = d.get('id')
        if not dev_id:
            continue
        if d.get('sub'):
            # subdispositivo de gateway (Zigbee/BLE): o controle local exige o gateway
            resumo['ignorados'].append(d.get('name') or dev_id)
            continue
        anterior = atuais.get(dev_id, {})
        mapa = nuvem.getmapping(d.get('product_id'), dev_id) or {}
        dev = {
            'id': dev_id,
            'nome': d.get('name') or dev_id,
            'apelido': anterior.get('apelido', ''),
            'chave': d.get('key', ''),
            'categoria': d.get('category', ''),
            'produto': d.get('product_name', ''),
            'mac': d.get('mac', ''),
            'ip': anterior.get('ip', ''),
            'ip_manual': anterior.get('ip_manual', ''),
            'versao': anterior.get('versao', ''),
            'visto_em': anterior.get('visto_em'),
            'canais': _canais(mapa, anterior.get('canais'), d.get('category', '')),
            'medidas': _medidas(mapa),
        }
        novos[dev_id] = dev
        (resumo['atualizados'] if anterior else resumo['novos']).append(dev['nome'])

    resumo['removidos'] = [v.get('nome', k) for k, v in atuais.items() if k not in novos]
    store.salvar_dispositivos(novos)
    log.warning('sincronização: %s', {k: len(v) for k, v in resumo.items()})
    return resumo
