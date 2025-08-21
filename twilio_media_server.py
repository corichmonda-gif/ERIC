from flask import Flask
from flask_sockets import Sockets
import base64
import json

app = Flask(__name__)
sockets = Sockets(app)

@app.route('/media')
def not_a_websocket():
    return "This endpoint only supports WebSockets.", 400

@sockets.route('/media')
def media_stream(ws):
    print("★ WebSocket connected")
    while not ws.closed:
        message = ws.receive()
        if message is None:
            break
        try:
            data = json.loads(message)
            if data.get("event") == "media":
                audio = base64.b64decode(data["media"]["payload"])
                print(f"Received audio chunk ({len(audio)} bytes)")
            elif data.get("event") == "stop":
                print("★ WebSocket stream stopped")
        except Exception as e:
            print("Error processing message:", e)

if __name__ == "__main__":
    from gevent import pywsgi
    from geventwebsocket.handler import WebSocketHandler
    server = pywsgi.WSGIServer(("0.0.0.0", 8765), app, handler_class=WebSocketHandler)
    print("Listening on http://localhost:8765 ...")
    server.serve_forever()
