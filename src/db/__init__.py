"""DB layer: SQLAlchemy models + session."""
from .models import Base, User, File, Equipment, Diagnosis, Feedback, Alert
from .session import engine, SessionLocal, init_db, get_session
