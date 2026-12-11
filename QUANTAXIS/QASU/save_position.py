import logging

from pymongo import DESCENDING, ASCENDING
from QUANTAXIS.QAUtil import DATABASE

LOGGER = logging.getLogger(__name__)
"""对于POSITION的增删改查
"""


def save_position(message, collection=DATABASE.positions):
    """save account

    Arguments:
        message {[type]} -- [description]

    Keyword Arguments:
        collection {[type]} -- [description] (default: {DATABASE})
    """
    try:
        collection.create_index(
            [("account_cookie", ASCENDING), ("portfolio_cookie", ASCENDING), ("user_cookie", ASCENDING), ("position_id", ASCENDING)], unique=True)
    except Exception as exc:  # noqa: BLE001 - 索引失败不阻断写入，但必须留痕
        LOGGER.warning('save_position: create_index failed: %s: %s', type(exc).__name__, exc)
    collection.update_one(
        {'account_cookie': message['account_cookie'], 'position_id': message['position_id'],
            'portfolio_cookie': message['portfolio_cookie'], 'user_cookie': message['user_cookie']},
        {'$set': message},
        upsert=True
    )
