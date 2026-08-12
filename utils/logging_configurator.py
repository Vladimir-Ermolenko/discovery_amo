import logging
import sys
from logging import Logger
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any


class SuppressNoisyUvicornWarnings(logging.Filter):
    """
    Keep uvicorn's malformed-request warnings out of info.log.

    They are dropped from the log file only — the stdout handler still emits
    them, so systemd keeps them in the journal and the evidence needed for the
    investigation below is not thrown away.

    TODO: this mutes the symptom, it does not explain it. Something regularly
    sends bytes that are not valid HTTP to port 8080. Most likely internet
    scanners probing a publicly reachable port (a TLS handshake sent to a plain
    HTTP port looks exactly like this), which is harmless. But it could equally
    be a real webhook sender truncating a POST, and that delivery is then lost
    silently: uvicorn answers 400 from the HTTP parser, before the request ever
    reaches FastAPI, so nothing appears in the access log or our handlers.
    To find out:
        journalctl -u <service> --since "1 day ago" \\
            | grep -E "Invalid HTTP request|Received update from|Received WhatCRM"
        # interleaved with real webhook traffic -> a sender is broken
        # at unrelated times -> scanners
        tcpdump -i any -nn -A 'tcp port 8080' -c 200
    Then either firewall 8080 to the BotHunter / WhatCRM / amoCRM senders or fix
    the sender, and delete this filter.
    """

    SUPPRESSED_MESSAGES = ("Invalid HTTP request received.",)

    def filter(self, record: logging.LogRecord) -> bool:
        return record.getMessage() not in self.SUPPRESSED_MESSAGES


class LoggingConfigurator:

    @staticmethod
    def get_uvicorn_log_config() -> dict[str, Any]:
        """
        Make uvicorn log through the root logger instead of its own handler.

        By default uvicorn gives the "uvicorn" logger a private stderr handler
        and sets propagate=False, so everything it reports on its own behalf –
        "[Errno 48] Address already in use", "Application startup failed",
        "Exception in ASGI application", "Invalid HTTP request received" –
        goes to stderr only. It reaches journalctl but never info.log.

        Leaving those loggers without handlers and letting records propagate
        sends them to the root handlers configured by get_logger(), so uvicorn
        and application logs share one file and one format. Pass the result as
        uvicorn.run(log_config=...).

        The access logger is deliberately left as uvicorn ships it – its own
        stdout handler, propagate=False – so it keeps going to journald only.
        One line per request would otherwise double the size of info.log while
        duplicating what each endpoint already logs with the full payload.
        """
        return {
            "version": 1,
            # never touch the root logger / app loggers set up by get_logger()
            "disable_existing_loggers": False,
            "formatters": {
                "access": {
                    "()": "uvicorn.logging.AccessFormatter",
                    "fmt": '%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
                },
            },
            "handlers": {
                "access": {
                    "formatter": "access",
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                },
            },
            "loggers": {
                "uvicorn": {"handlers": [], "level": "INFO", "propagate": True},
                "uvicorn.error": {"handlers": [], "level": "INFO", "propagate": True},
                "uvicorn.access": {
                    "handlers": ["access"],
                    "level": "INFO",
                    "propagate": False,
                },
            },
        }

    @staticmethod
    def get_named_logger(name: str, log_rel_path: str, log_file_name: str) -> Logger:
        logger = logging.getLogger(name)
        if logger.handlers:
            return logger
        logger.setLevel(logging.INFO)
        logger.propagate = False
        formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s', '%m-%d-%Y %H:%M:%S')
        stdout_handler = logging.StreamHandler(sys.stdout)
        stdout_handler.setLevel(logging.INFO)
        stdout_handler.setFormatter(formatter)
        log_folder_path = Path(__file__).parent.parent.joinpath(log_rel_path)
        log_folder_path.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(filename=log_folder_path.joinpath(log_file_name), mode='a',
                                           maxBytes=50*1024*1024, backupCount=10)
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        logger.addHandler(stdout_handler)
        return logger

    @staticmethod
    def get_logger(log_rel_path: str, log_file_name: str) -> Logger:
        logger = logging.getLogger()
        if logger.hasHandlers():
            logger.handlers.clear()

        logger.setLevel(logging.INFO)
        formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s', '%m-%d-%Y %H:%M:%S')
        stdout_handler = logging.StreamHandler(sys.stdout)
        stdout_handler.setLevel(logging.INFO)
        stdout_handler.setFormatter(formatter)

        log_folder_path = Path(__file__).parent.parent.joinpath(log_rel_path)
        log_folder_path.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(filename=log_folder_path.joinpath(log_file_name), mode='a',
                                           maxBytes=50*1024*1024, backupCount=10)
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(formatter)
        # on the file handler only, so the journal keeps a copy
        file_handler.addFilter(SuppressNoisyUvicornWarnings())

        logger.addHandler(file_handler)
        logger.addHandler(stdout_handler)

        return logger
