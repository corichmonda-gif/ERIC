# twilio_audio_listener.py — Deepgram + send updates to Node/UI
import asyncio
import websockets
import base64
import json
import os
import sys
from datetime import datetime

from rag_service import answer_with_rag  # your RAG function

DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
if not DEEPGRAM_API_KEY:
    print("❌ Missing Deepgram API Key. Set DEEPGRAM_API_KEY in your environment.")
    sys.exit(1)

DG_ENDPOINT = (
    "wss://api.deepgram.com/v1/listen"
    "?punctuate=true"
    "&language=en-US"
    "&encoding=mulaw"
    "&sample_rate=8000"
)

async def deepgram_connection(audio_generator, send_to_node):
    # send_to_node: coroutine that pushes JSON back to Node (which broadcasts to UI)
    try:
        async with websockets.connect(
            DG_ENDPOINT,
            extra_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"}
        ) as dg_ws:
            print("✅ Connected to Deepgram WebSocket")

            async def receive_transcripts():
                try:
                    async for message in dg_ws:
                        data = json.loads(message)
                        if data.get("type") == "Results":
                            is_final = bool(data.get("is_final"))
                            alt = (data.get("channel", {})
                                   .get("alternatives", [{}])[0])
                            transcript = (alt.get("transcript") or "").strip()

                            # Always stream partials to UI for debugging
                            payload = {
                                "type": "transcript",
                                "final": is_final,
                                "text": transcript,
                                "at": datetime.utcnow().isoformat() + "Z"
                            }
                            await send_to_node(payload)

                            if is_final and transcript:
                                # Run RAG and push suggestions
                                try:
                                    rag = answer_with_rag(transcript)
                                    await send_to_node({
                                        "type": "suggestions",
                                        "for": transcript,
                                        "answer": rag["answer"],
                                        "sources": rag.get("sources", []),
                                        "at": datetime.utcnow().isoformat() + "Z"
                                    })
                                except Exception as e:
                                    await send_to_node({
                                        "type": "error",
                                        "stage": "rag",
                                        "message": str(e)
                                    })
                except websockets.exceptions.ConnectionClosedOK:
                    print("🔌 Deepgram WebSocket closed cleanly.")
                except Exception as e:
                    print("⚠️ Error receiving from Deepgram:", e)

            receiver_task = asyncio.create_task(receive_transcripts())

            try:
                async for audio_chunk in audio_generator:
                    try:
                        await dg_ws.send(audio_chunk)  # raw binary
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
                await receiver_task
    except Exception as e:
        print("❌ Failed to connect to Deepgram WebSocket:", e)

async def handle_node_connection(node_ws):
    print("🟢 Node connected — streaming audio to Deepgram and sending updates back...")

    audio_queue = asyncio.Queue()

    async def audio_generator():
        while True:
            audio = await audio_queue.get()
            if audio is None:
                break
            yield audio

    async def send_to_node(obj: dict):
        try:
            await node_ws.send(json.dumps(obj))
        except Exception as e:
            print("⚠️ Failed to send update to Node:", e)

    dg_task = asyncio.create_task(deepgram_connection(audio_generator(), send_to_node))

    try:
        async for message in node_ws:
            try:
                data = json.loads(message)
                if "audio" in data and data["audio"]:
                    audio = base64.b64decode(data["audio"])
                    await audio_queue.put(audio)
                else:
                    print("⚠️ Invalid message from Node:", data)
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
