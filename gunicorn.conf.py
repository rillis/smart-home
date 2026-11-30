import os

bind = f"0.0.0.0:{os.environ.get('PORTA', '8000')}"
workers = 1  # um processo só: a descoberta, a automação e as travas por dispositivo ficam num lugar
threads = 8
timeout = 30
accesslog = None
errorlog = '-'
loglevel = 'warning'
