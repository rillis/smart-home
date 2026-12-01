"""Arquivos JSON em data/: dispositivos (com as chaves locais) e regras de automação."""
import json
import os
import threading
import time
from pathlib import Path


class Store:
    def __init__(self, pasta):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _ler(self, nome, padrao):
        caminho = self.pasta / nome
        with self._lock:
            if not caminho.exists():
                return padrao
            with open(caminho, encoding='utf-8') as f:
                return json.load(f)

    def _gravar(self, nome, dados):
        caminho = self.pasta / nome
        tmp = caminho.with_suffix('.tmp')
        with self._lock:
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(dados, f, ensure_ascii=False, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, caminho)

    # dispositivos: {id: {...}}
    def dispositivos(self):
        return self._ler('dispositivos.json', {})

    def dispositivo(self, dev_id):
        return self.dispositivos().get(dev_id)

    def salvar_dispositivos(self, dados):
        self._gravar('dispositivos.json', dados)

    def alterar_dispositivo(self, dev_id, funcao):
        """Lê, aplica funcao(dispositivo) e grava, tudo sob a trava. Devolve o dispositivo ou None."""
        with self._lock:
            dados = self.dispositivos()
            dev = dados.get(dev_id)
            if dev is None:
                return None
            funcao(dev)
            self.salvar_dispositivos(dados)
            return dev

    def atualizar_rede(self, dev_id, ip, versao):
        """Grava IP e versão vistos na rede. Devolve True se mudou algo."""
        with self._lock:
            dados = self.dispositivos()
            dev = dados.get(dev_id)
            if dev is None:
                return False
            dev['visto_em'] = int(time.time())
            mudou = dev.get('ip') != ip or (versao and dev.get('versao') != versao)
            dev['ip'] = ip
            if versao:
                dev['versao'] = versao
            self.salvar_dispositivos(dados)
            return mudou

    # regras: [{...}]
    def regras(self):
        return self._ler('regras.json', [])

    def salvar_regras(self, regras):
        self._gravar('regras.json', regras)

    # configurações do painel: {'tarifa_kwh': float}
    def config(self):
        return self._ler('config.json', {})

    def salvar_config(self, config):
        self._gravar('config.json', config)

    # consumo estimado: {id: {dia: wh}}
    def consumo(self):
        return self._ler('consumo.json', {})

    def salvar_consumo(self, consumo):
        self._gravar('consumo.json', consumo)

    # atalhos: [{...}], na ordem em que aparecem no painel
    def atalhos(self):
        return self._ler('atalhos.json', [])

    def salvar_atalhos(self, atalhos):
        self._gravar('atalhos.json', atalhos)

    # histórico de quedas: [{dispositivo, inicio, fim, segundos, erro}]
    def historico(self):
        return self._ler('historico.json', [])

    def salvar_historico(self, eventos):
        self._gravar('historico.json', eventos)
