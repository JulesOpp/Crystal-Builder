import logging

logger = logging.getLogger("pormake2")
logger.propagate = False
logger.setLevel(logging.DEBUG)

console_log_handler = logging.StreamHandler()
console_log_handler.setLevel(logging.INFO)
console_log_handler.setFormatter(logging.Formatter(fmt=">>> %(message)s"))
if not logger.handlers:
    logger.addHandler(console_log_handler)


def disable_print():
    console_log_handler.setLevel(logging.WARNING)


def enable_print():
    console_log_handler.setLevel(logging.INFO)
