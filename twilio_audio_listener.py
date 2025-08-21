# twilio_audio_listener.py — Manual WebSocket to Deepgram API
import asyncio
import websockets
import base64
import json
import os
import sys

DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
if not DEEPGRAM_API_KEY:
    print("❌ Missing Deepgram API Key. Set DEEPGRAM_API_KEY in your environment.")
    sys.exit(1)

# We're telling Deepgram that we're sending 8kHz μ-law audio
DEEPGRAM_WS_ENDPOINT = (
    "wss://api.deepgram.com/v1/listen"
    "?punctuate=true"
    "&language=en-US"
    "&encoding=mulaw"
    "&sample_rate=8000"
)

async def deepgram_connection(audio_generator):
    try:
        async with websockets.connect(
            DEEPGRAM_WS_ENDPOINT,
            extra_headers={
                "Authorization": f"Token {DEEPGRAM_API_KEY}",
                "Content-Type": "audio/mulaw; rate=8000"
            }
        ) as dg_ws:
            print("✅ Connected to Deepgram WebSocket!")

            async def receive_transcripts():
                try:
                    async for message in dg_ws:
                        try:
                            data = json.loads(message)
                            print("📦 Raw Deepgram message:", json.dumps(data, indent=2))
                            if 'channel' in data and 'alternatives' in data['channel']:
                                transcript = data['channel']['alternatives'][0].get('transcript')
                                if transcript:
                                    print("📝 Transcript:", transcript)
                        except Exception as e:
                            print("⚠️ Error parsing Deepgram message:", e)
                except websockets.exceptions.ConnectionClosedOK:
                    print("🔌 Deepgram WebSocket closed cleanly.")
                except Exception as e:
                    print("⚠️ Error receiving from Deepgram:", e)

            receive_task = asyncio.create_task(receive_transcripts())

            try:
                async for audio_chunk in audio_generator:
                    try:
                        print("📤 Sending audio to Deepgram:", audio_chunk[:16].hex())
                        await dg_ws.send(audio_chunk)  # ← send raw binary, not JSON
                    except websockets.exceptions.ConnectionClosed:
                        print("🔌 Deepgram WebSocket closed while sending audio.")
                        break
                    except Exception as e:
                        print("⚠️ Error sending audio chunk to Deepgram:", e)
            finally:
                try:
                    await dg_ws.send(json.dumps({"type": "CloseStream"}))
                except Exception:
                    pass
                await receive_task
    except Exception as e:
        print("❌ Failed to connect to Deepgram WebSocket:", e)


async def handle_node_connection(websocket):
    print("🟢 Node connected — waiting for audio to start Deepgram stream...")

    audio_queue = asyncio.Queue()

    async def audio_generator():
        while True:
            audio = await audio_queue.get()
            if audio is None:
                break
            yield audio

    dg_task = asyncio.create_task(deepgram_connection(audio_generator()))

    try:
        async for message in websocket:
            try:
                data = json.loads(message)
                if "audio" in data and data["audio"]:
                    try:
                        audio = base64.b64decode(data["audio"])
                        sample_vals = list(audio)
                        min_val = min(sample_vals)
                        max_val = max(sample_vals)
                        print(f"🔉 Received audio chunk: {len(audio)} bytes | Range: {min_val}-{max_val}")
                        await audio_queue.put(audio)
                    except Exception as decode_err:
                        print("⚠️ Failed to decode audio:", decode_err)
                else:
                    print("⚠️ Invalid message format or empty audio:", data)
            except Exception as e:
                print("⚠️ Inner loop error:", e)
    except Exception as e:
        print("⚠️ Outer error:", e)
    finally:
        await audio_queue.put(None)
        await dg_task


async def main():
    async with websockets.serve(handle_node_connection, "localhost", 9000):
        print("👂 Python listener running at ws://localhost:9000")
        await asyncio.Future()

if __name__ == "__main__":
    print("Connecting to Node and Deepgram WebSocket…")
    asyncio.run(main())
