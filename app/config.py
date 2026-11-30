import os
from dataclasses import dataclass


@dataclass
class Config:
    tuya_access_id: str = ''
    tuya_access_secret: str = ''
    tuya_regiao: str = 'us'
    pasta_dados: str = 'data'

    @classmethod
    def do_ambiente(cls):
        return cls(
            tuya_access_id=os.environ.get('TUYA_ACCESS_ID', '').strip(),
            tuya_access_secret=os.environ.get('TUYA_ACCESS_SECRET', '').strip(),
            tuya_regiao=os.environ.get('TUYA_REGION', '').strip() or 'us',
            pasta_dados=os.environ.get('PASTA_DADOS', 'data'),
        )

    @property
    def nuvem_configurada(self):
        return bool(self.tuya_access_id and self.tuya_access_secret)
