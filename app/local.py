"""Controle pela rede local (protocolo Tuya 3.x, porta 6668 do dispositivo)."""
import threading
from concurrent.futures import ThreadPoolExecutor

import tinytuya


class ErroDispositivo(Exception):
    pass


class CanalInexistente(ErroDispositivo):
    pass


class Controle:
    def __init__(self, store, timeout=3, fabrica=None):
        self.store = store
        self.timeout = timeout
        self._fabrica = fabrica or self._criar
        self._travas = {}
        self._travas_lock = threading.Lock()

    def _trava(self, dev_id):
        # os dispositivos aceitam poucas conexões ao mesmo tempo: uma por vez
        with self._travas_lock:
            return self._travas.setdefault(dev_id, threading.Lock())

    def _criar(self, dev):
        d = tinytuya.Device(dev['id'], dev['ip'], dev['chave'], version=float(dev.get('versao') or 3.4),
                            connection_timeout=self.timeout, connection_retry_limit=1,
                            connection_retry_delay=1)
        d.set_socketTimeout(self.timeout)
        return d

    def _dispositivo(self, dev_id):
        dev = self.store.dispositivo(dev_id)
        if dev is None:
            raise KeyError(dev_id)
        if not dev.get('ip'):
            raise ErroDispositivo('IP ainda não descoberto na rede')
        if not dev.get('chave'):
            raise ErroDispositivo('sem chave local; sincronize com a nuvem')
        return dev

    @staticmethod
    def _canais(dev, dps):
        return {c['dp']: dps.get(c['dp']) for c in dev.get('canais', [])}

    def estado(self, dev_id):
        try:
            dev = self._dispositivo(dev_id)
        except ErroDispositivo as e:
            return {'online': False, 'erro': str(e), 'canais': {}}
        try:
            with self._trava(dev_id):
                r = self._fabrica(dev).status()
        except Exception as e:
            return {'online': False, 'erro': str(e) or e.__class__.__name__, 'canais': {}}
        if not isinstance(r, dict) or 'dps' not in r:
            erro = r.get('Error') if isinstance(r, dict) else None
            return {'online': False, 'erro': erro or 'sem resposta', 'canais': {}}
        return {'online': True, 'erro': None, 'canais': self._canais(dev, r['dps'])}

    def estados(self, ids):
        if not ids:
            return {}
        with ThreadPoolExecutor(max_workers=min(8, len(ids))) as ex:
            return dict(zip(ids, ex.map(self.estado, ids)))

    def definir(self, dev_id, dp, ligado):
        dev = self._dispositivo(dev_id)
        if dp not in {c['dp'] for c in dev.get('canais', [])}:
            raise CanalInexistente(f'o dispositivo não tem o botão {dp}')
        try:
            with self._trava(dev_id):
                d = self._fabrica(dev)
                r = d.set_value(int(dp), bool(ligado))
                if isinstance(r, dict) and r.get('Error'):
                    raise ErroDispositivo(r['Error'])
                st = d.status()
        except ErroDispositivo:
            raise
        except Exception as e:
            raise ErroDispositivo(str(e) or e.__class__.__name__) from e
        if not isinstance(st, dict) or 'dps' not in st:
            # comando foi aceito, mas a leitura falhou: devolve o valor pedido
            return {'online': True, 'erro': None, 'canais': {dp: bool(ligado)}}
        return {'online': True, 'erro': None, 'canais': self._canais(dev, st['dps'])}
