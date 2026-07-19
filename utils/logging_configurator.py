import logging
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler
from logging import Logger


class LoggingConfigurator:

    @staticmethod
    def get_named_logger(name: str, log_rel_path: str, log_file_name: str) -> Logger:
        logger = logging.getLogger(name)
        if logger.hasHandlers():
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

        logger.addHandler(file_handler)
        logger.addHandler(stdout_handler)

        return logger
