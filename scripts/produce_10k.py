from common.kafka_io import SafeProducer

with SafeProducer() as p:
    for i in range(10_000):
        p.produce("iot.raw", key=f"e{i % 24}".encode(), value=b'{"x":1}')
print("produce 10k OK", "errors", p.delivery_errors, "delivered", p.delivered)
