import json
import sys
import time

mode = sys.argv[1]
for line in sys.stdin:
    message = json.loads(line)
    if 'id' not in message:
        continue
    method = message['method']
    if mode == 'timeout':
        time.sleep(10)
        continue
    if method == 'initialize':
        result = {}
    elif method == 'account/rateLimits/read':
        if mode == 'auth':
            print(json.dumps({'id': message['id'], 'error': {'code': -1, 'message': '401 unauthorized SECRET'}}), flush=True)
            continue
        if mode == 'eof':
            break
        result = {'rateLimits': {'primary': {'usedPercent': 78, 'windowDurationMins': 300, 'resetsAt': 10000}}}
    else:
        raise RuntimeError('Forbidden request: ' + method)
    print(json.dumps({'method': 'unrelated', 'params': {}}), flush=True)
    print(json.dumps({'id': message['id'], 'result': result}), flush=True)
