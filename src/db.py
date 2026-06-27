from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base, Session as OrmSession
from sqlalchemy.engine import Engine

Base = declarative_base()
Session = sessionmaker()


def init_db(db_path: str = 'wogu_ledger.db') -> Engine:
    """初始化SQLite数据库

    确保所有模型已导入后再调用此函数，否则表不会被创建。

    Args:
        db_path: 数据库文件路径，默认为项目根目录下的wogu_ledger.db

    Returns:
        配置好的SQLAlchemy Engine对象
    """
    import src.models  # noqa: F401 确保模型注册到 Base.metadata
    engine = create_engine(f'sqlite:///{db_path}', echo=False)
    Base.metadata.create_all(engine)
    Session.configure(bind=engine)
    return engine


def get_session() -> OrmSession:
    """获取数据库会话

    Returns:
        配置好的数据库会话对象
    """
    return Session()