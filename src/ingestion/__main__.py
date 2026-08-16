from ingestion.mqtt_transport import load_dotenv
import logging
import os

load_dotenv()
logging.basicConfig(level=logging.INFO)

mode = os.environ.get("INGEST_MODE", "").strip().lower()
if not mode:
    host = os.environ.get("BTC_MQTT_HOST", "localhost")
    mode = "mqtt" if host and host not in ("localhost", "127.0.0.1") else "kafka"

if mode == "mqtt":
    from ingestion.mqtt_ingest import run

    run()
else:
    from ingestion.normalizer import main

    main()
