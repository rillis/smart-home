"""Escuta os broadcasts UDP dos dispositivos Tuya para saber o IP e a versão do protocolo."""
import json
import logging
import select
import socket
import threading

from tinytuya.core import decrypt_udp

log = logging.getLogger(__name__)

PORTAS = (6666, 6667)  # 6666: protocolo 3.1 sem criptografia; 6667: 3.3 em diante


def interpretar(dados):
    """Devolve (gwId, versão) de um broadcast, ou None."""
    try:
        texto = decrypt_udp(dados)
        info = json.loads(texto)
    except Exception:
        return None
    gw = info.get('gwId') or info.get('devId')
    if not gw:
        return None
    return gw, str(info.get('version') or '')


class Descoberta(threading.Thread):
    def __init__(self, store):
        super().__init__(daemon=True, name='descoberta')
        self.store = store
        self._parar = threading.Event()

    def _abrir(self):
        socks = []
        for porta in PORTAS:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, 'SO_REUSEPORT'):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            try:
                s.bind(('', porta))
                socks.append(s)
            except OSError as e:
                log.warning('descoberta: não deu para escutar a porta UDP %s: %s', porta, e)
                s.close()
        return socks

    def processar(self, dados, ip):
        r = interpretar(dados)
        if not r:
            return
        gw, versao = r
        if self.store.atualizar_rede(gw, ip, versao):
            log.warning('descoberta: %s em %s (versão %s)', gw, ip, versao)

    def run(self):
        socks = self._abrir()
        if not socks:
            return
        while not self._parar.is_set():
            prontos, _, _ = select.select(socks, [], [], 1)
            for s in prontos:
                try:
                    dados, (ip, _) = s.recvfrom(4096)
                    self.processar(dados, ip)
                except Exception:
                    log.exception('descoberta: erro ao processar broadcast')

    def parar(self):
        self._parar.set()
