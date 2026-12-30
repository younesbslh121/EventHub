"""Durable fanout broker, publisher confirms, transactional outbox and inbox.
One queue per subscribing capability, shared by its replicas. Poison events go to DLQ.
"""

import json, os, threading, time
import pika
from sqlalchemy import select, update
from opentelemetry import trace
from opentelemetry.propagate import extract
from shared.store import outbox
from shared.telemetry import log, PENDING

SUBSCRIPTIONS = {
    "catalog": ["ReserveSeats", "CommitSeats", "ReleaseSeats"],
    "orders": [
        "SeatsHeld",
        "SeatsRejected",
        "PaymentSucceeded",
        "PaymentFailed",
        "SeatsCommitted",
        "SeatCommitFailed",
        "TicketsIssued",
        "TicketsRevoked",
        "SeatsReleased",
        "PaymentRefunded",
        "ReservationExpired",
        "EventCancelled",
    ],
    "payments": ["ChargePayment", "RefundPayment"],
    "tickets": ["IssueTickets", "RevokeTickets"],
    "reporting": ["OrderConfirmed", "OrderCancelled", "CatalogChanged"],
    "notifications": ["OrderConfirmed", "OrderCancelled", "SendReminder"],
    "ticket-function": ["TicketIssued"],
}


def connect():
    p = pika.URLParameters(
        os.getenv("AMQP_URL", "amqp://eventhub:eventhub@rabbitmq:5672/")
    )
    p.heartbeat = 60
    p.blocked_connection_timeout = 10
    p.socket_timeout = 5
    c = pika.BlockingConnection(p)
    ch = c.channel()
    ch.exchange_declare(exchange="eventhub", exchange_type="topic", durable=True)
    ch.exchange_declare(exchange="dead", exchange_type="fanout", durable=True)
    ch.queue_declare(queue="dead-letters", durable=True)
    ch.queue_bind(queue="dead-letters", exchange="dead")
    # Declare all queues before publishing, so a service starting late loses no event.
    for name, types in SUBSCRIPTIONS.items():
        ch.queue_declare(
            queue=name, durable=True, arguments={"x-dead-letter-exchange": "dead"}
        )
        for typ in types:
            ch.queue_bind(queue=name, exchange="eventhub", routing_key=typ)
    return c, ch


def publisher(store, stop):
    while not stop.is_set():
        try:
            c, ch = connect()
            ch.confirm_delivery()
            while not stop.is_set():
                with store.transaction() as tx:
                    rows = (
                        tx.c.execute(
                            select(outbox)
                            .where(outbox.c.sent == 0)
                            .limit(100)
                            .with_for_update(skip_locked=True)
                        )
                        .mappings()
                        .all()
                    )
                    PENDING.set(len(rows))
                    for row in rows:
                        m = json.loads(row["payload"])
                        with trace.get_tracer("outbox").start_as_current_span(
                            "publish " + m["type"], context=extract(m.get("trace", {}))
                        ) as span:
                            span.set_attribute("messaging.system", "rabbitmq")
                            span.set_attribute("messaging.destination.name", "eventhub")
                            ch.basic_publish(
                                "eventhub",
                                m["type"],
                                row["payload"],
                                pika.BasicProperties(
                                    delivery_mode=2,
                                    content_type="application/json",
                                    message_id=m["id"],
                                ),
                                mandatory=True,
                            )
                        tx.c.execute(
                            update(outbox)
                            .where(outbox.c.id == row["id"])
                            .values(sent=1)
                        )
                c.process_data_events(time_limit=0.1)
                stop.wait(0.1)
            c.close()
        except Exception as e:
            log("publisher_unavailable", error=type(e).__name__)
            stop.wait(2)


def consumer(name, handler, stop):
    if name not in SUBSCRIPTIONS:
        return
    while not stop.is_set():
        try:
            c, ch = connect()
            ch.basic_qos(prefetch_count=1)

            def callback(channel, method, properties, body):
                try:
                    m = json.loads(body)
                    if (
                        not isinstance(m, dict)
                        or not all(k in m for k in ("id", "type", "data"))
                        or not isinstance(m.get("data"), dict)
                        or not isinstance(m.get("trace", {}), dict)
                    ):
                        raise ValueError("Invalid message envelope")
                except (ValueError, TypeError):
                    log("invalid_message_envelope")
                    channel.basic_nack(method.delivery_tag, requeue=False)
                    return
                with trace.get_tracer(name).start_as_current_span(
                    "consume " + m["type"], context=extract(m.get("trace", {}))
                ):
                    try:
                        if m.get("schema_version") != 1:
                            raise ValueError("Unsupported message schema")
                        handler(m)
                        channel.basic_ack(method.delivery_tag)
                    except (ValueError, KeyError) as e:
                        log("invalid_message", message_id=m.get("id"), error=str(e))
                        channel.basic_nack(method.delivery_tag, requeue=False)
                    except Exception as e:
                        log("consumer_retry", message_id=m.get("id"), error=str(e))
                        time.sleep(1)
                        channel.basic_nack(method.delivery_tag, requeue=True)

            ch.basic_consume(name, callback)
            while not stop.is_set():
                c.process_data_events(time_limit=1)
            c.close()
        except Exception as e:
            log("consumer_disconnected", error=type(e).__name__)
            stop.wait(2)


def start(name, store, handler, tick=None):
    stop = threading.Event()
    threads = []
    tasks = [lambda: publisher(store, stop), lambda: consumer(name, handler, stop)]
    if tick:

        def timer():
            while not stop.wait(1):
                try:
                    tick()
                except Exception as e:
                    log("tick_retry", error=str(e))

        tasks.append(timer)
    for task in tasks:
        t = threading.Thread(target=task, daemon=True)
        t.start()
        threads.append(t)
    return stop, threads
