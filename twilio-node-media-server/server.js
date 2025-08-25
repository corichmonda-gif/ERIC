// server.js
const WebSocket = require('ws');
const http = require('http');
const express = require('express');

const app = express();
const server = http.createServer(app);

// ---- Twilio Media Stream WebSocket ----
const twilioWSS = new WebSocket.Server({ noServer: true });

// ---- UI WebSocket ----
const uiWSS = new WebSocket.Server({ noServer: true });
let uiClients = [];

// Broadcast helper to all UI clients
function broadcastToUI(message) {
  uiClients.forEach((client) => {
    if (client.readyState === WebSocket.OPEN) {
      client.send(JSON.stringify(message));
    }
  });
}

// Handle upgrade manually so we can support multiple paths
server.on('upgrade', (req, socket, head) => {
  if (req.url === '/media') {
    twilioWSS.handleUpgrade(req, socket, head, (ws) => {
      twilioWSS.emit('connection', ws, req);
    });
  } else if (req.url === '/ui') {
    uiWSS.handleUpgrade(req, socket, head, (ws) => {
      uiWSS.emit('connection', ws, req);
    });
  } else {
    socket.destroy();
  }
});

// ---- UI Connections ----
uiWSS.on('connection', (ws) => {
  console.log('🌐 UI WebSocket connected');
  uiClients.push(ws);

  ws.on('close', () => {
    console.log('🌐 UI WebSocket disconnected');
    uiClients = uiClients.filter((c) => c !== ws);
  });
});

// ---- Twilio Media Connections ----
twilioWSS.on('connection', (ws) => {
  console.log('★ Twilio WebSocket connected');

  ws.on('message', (msg) => {
    try {
      const data = JSON.parse(msg);

      if (data.event === 'media') {
        const payload = data.media.payload;

        // Forward to UI for debugging
        broadcastToUI({ type: 'audio_chunk', size: payload.length });
      } else if (data.event === 'stop') {
        console.log('★ Twilio stream stopped');
        broadcastToUI({ type: 'stream_stop' });
      }
    } catch (err) {
      console.error('Error processing Twilio message:', err);
    }
  });

  ws.on('close', () => {
    console.log('★ Twilio WebSocket connection closed');
    broadcastToUI({ type: 'stream_closed' });
  });
});

// ---- Start server ----
server.listen(8765, () => {
  console.log('✅ Node.js WebSocket server running at http://localhost:8765');
  console.log('   • Twilio connects to ws://localhost:8765/media');
  console.log('   • UI connects to ws://localhost:8765/ui');
});
