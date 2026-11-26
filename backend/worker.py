import time
from app import create_app
app = create_app()
while True:
    result = app.test_cli_runner().invoke(args=['tick'])
    if result.exit_code:
        print('Worker could not process records. Check Oracle configuration.', flush=True)
    time.sleep(10)
