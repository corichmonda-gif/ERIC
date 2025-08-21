// server.js
const WebSocket = require('ws');
const http = require('http');
const express = require('express');
const { TextDecoder } = require('util');
const app = express();
const server = http.createServer(app);

// WebSocket server for Twilio Media Streams
const wss = new WebSocket.Server({ server, path: '/media' });

// Connect to Python WebSocket listener (at ws://localhost:9000/listener)
let pythonSocket;
function connectToPython() {
  pythonSocket = new WebSocket('ws://localhost:9000/listener');

  pythonSocket.on('open', () => {
    console.log('✅ Connected to Python WebSocket');
  });

  pythonSocket.on('error', (err) => {
    console.error('❌ Python WebSocket error:', err.message);
  });

  pythonSocket.on('close', () => {
    console.log('🔁 Python WebSocket closed. Retrying in 1s...');
    setTimeout(connectToPython, 1000);
  });
}

connectToPython();

wss.on('connection', function connection(ws) {
  console.log('★ Twilio WebSocket connected');

  ws.on('message', function incoming(message) {
    try {
      const data = JSON.parse(message);

      if (data.event === 'media') {
        const payload = data.media.payload;

        // Print the first 20 characters of the payload for sanity check
        console.log("🔹 Received Twilio audio payload (base64):", payload.slice(0, 20) + "...");

        // Log byte size after decoding
        try {
          const decoded = Buffer.from(payload, 'base64');
          console.log("📦 Decoded audio size:", decoded.length, "bytes");
        } catch (decodeErr) {
          console.error("❌ Error decoding base64 from Twilio:", decodeErr);
        }

        // Forward to Python
        if (pythonSocket && pythonSocket.readyState === WebSocket.OPEN) {
          pythonSocket.send(JSON.stringify({ audio: payload }));
        } else {
          console.warn("⚠️ Python WebSocket not ready. Dropping audio.");
        }
      } else if (data.event === 'stop') {
        console.log('★ Twilio stream stopped');
      }
    } catch (err) {
      console.error('❌ Error processing Twilio message:', err);
    }
  });

  ws.on('close', () => {
    console.log('★ Twilio WebSocket connection closed');
  });
});

server.listen(8765, () => {
  console.log('✅ Node.js WebSocket server running at http://localhost:8765');
});
