""""""
# SQL-Alchemy User model with encrypted API key storage

from database import db
from datetime import datetime
import json
import os
import uuid
from flask_login import UserMixin
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    # The app's own stable user key (used throughout as session['user']['sub']).
    # New users get a random UUID; users from the Cognito era keep their old Cognito sub.
    # Sign-in methods map to a user through UserIdentity, not through this column.
    sub = db.Column(db.String(100), unique=True, nullable=False, default=lambda: uuid.uuid4().hex)
    encrypted_api_key = db.Column(db.Text, nullable=True)
    salt = db.Column(db.Text, nullable=True)  # Store as base64 string
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    google_calendar_id = db.Column(db.String(128), nullable=True)  # Dedicated Google Calendar ID for this user

    def __repr__(self):
        return f"User('{self.email}', '{self.name}')"

    def json(self):
        return {
            'id': self.id,
            'email': self.email,
            'name': self.name,
            'sub': self.sub,
            'has_api_key': bool(self.encrypted_api_key),
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }

    def set_api_key(self, api_key, master_key):
        """Encrypt and store the API key"""
        if not api_key:
            self.encrypted_api_key = None
            self.salt = None
            return
        
        # Generate a salt for this user
        salt = os.urandom(16)
        
        # Derive a key from the master key and salt
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(master_key.encode()))
        
        # Create Fernet cipher and encrypt the API key
        cipher = Fernet(key)
        encrypted_data = cipher.encrypt(api_key.encode())
        
        # Store the encrypted data as base64 string and salt as base64 string
        self.encrypted_api_key = base64.b64encode(encrypted_data).decode('utf-8')
        self.salt = base64.b64encode(salt).decode('utf-8')

    def get_api_key(self, master_key):
        """Decrypt and return the API key"""
        if not self.encrypted_api_key or not self.salt:
            return None
        
        try:
            # Decode the stored base64 strings back to bytes
            encrypted_data = base64.b64decode(self.encrypted_api_key.encode('utf-8'))
            salt = base64.b64decode(self.salt.encode('utf-8'))
            
            # Derive the key from the master key and salt
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=salt,
                iterations=100000,
            )
            key = base64.urlsafe_b64encode(kdf.derive(master_key.encode()))
            
            # Create Fernet cipher and decrypt the API key
            cipher = Fernet(key)
            decrypted_data = cipher.decrypt(encrypted_data)
            
            return decrypted_data.decode()
        except Exception as e:
            # If decryption fails, return None
            print(f"Failed to decrypt API key for user {self.id}: {e}")
            return None

    @classmethod
    def find_by_email(cls, email):
        """Find user by email"""
        return cls.query.filter_by(email=email).first()

    @classmethod
    def find_by_sub(cls, sub):
        """Find user by the app's user key (see `sub` above)"""
        return cls.query.filter_by(sub=sub).first()

    @classmethod
    def create_or_update(cls, email, name, sub):
        """Create a new user or update existing one"""
        user = cls.find_by_sub(sub)
        if user:
            # Update existing user
            user.email = email
            user.name = name
            user.updated_at = datetime.utcnow()
        else:
            # Create new user
            user = cls(email=email, name=name, sub=sub)
            db.session.add(user)
        
        db.session.commit()
        return user
    
    def get_lesson_progress(self, lesson_id):
        """Get progress for a specific lesson"""
        from models.lessons import UserProgress
        return UserProgress.query.filter_by(user_id=self.id, lesson_id=lesson_id).first()
    
    def get_or_create_lesson_progress(self, lesson_id):
        """Get existing progress for a lesson or create a new progress record"""
        from models.lessons import UserProgress
        return UserProgress.get_or_create(self.id, lesson_id)
    
    def mark_lesson_complete(self, lesson_id, percentage=100):
        """Mark a lesson as completed"""
        progress = self.get_or_create_lesson_progress(lesson_id)
        progress.mark_completed(percentage)
        return progress
    
    def update_lesson_progress(self, lesson_id, percentage, time_spent_minutes=None):
        """Update progress for a lesson"""
        progress = self.get_or_create_lesson_progress(lesson_id)
        progress.update_progress(percentage, time_spent_minutes)
        return progress
    
    def get_all_progress(self):
        """Get all progress records for this user"""
        return self.progress_records
    
    def get_completed_lessons(self):
        """Get all completed lessons"""
        return [p for p in self.progress_records if p.is_completed]
    
    def get_completion_stats(self):
        """Get overall completion statistics"""
        total_lessons = len(self.progress_records)
        completed_lessons = len(self.get_completed_lessons())
        
        if total_lessons == 0:
            return {
                'total_lessons': 0,
                'completed_lessons': 0,
                'completion_percentage': 0,
                'total_time_spent': 0
            }
        
        total_time_spent = sum(p.time_spent_minutes for p in self.progress_records)
        
        return {
            'total_lessons': total_lessons,
            'completed_lessons': completed_lessons,
            'completion_percentage': int((completed_lessons / total_lessons) * 100),
            'total_time_spent': total_time_spent
        }
    
    def get_next_recommended_lesson(self):
        """Get the next recommended lesson for the user"""
        from models.lessons import UserProgress, Lesson
        
        # First, try to find an incomplete lesson that the user has started
        in_progress = UserProgress.query.filter_by(
            user_id=self.id
        ).filter(
            UserProgress.is_completed == False,
            UserProgress.percentage_completed > 0
        ).order_by(UserProgress.last_accessed.desc()).first()
        
        if in_progress:
            return in_progress.lesson
        
        # If no in-progress lessons, find the next unstarted lesson
        # Get all lesson IDs that the user has progress for
        user_lesson_ids = [p.lesson_id for p in self.progress_records]
        
        # Find the first lesson that the user hasn't started
        next_lesson = Lesson.query.filter(
            ~Lesson.id.in_(user_lesson_ids) if user_lesson_ids else True
        ).order_by(Lesson.id).first()
        
        return next_lesson
    
    def get_chat_history(self, lesson_id):
        """Get chat for a specific lesson"""
        from models.lessons import Chat
        return Chat.query.filter_by(user_id=self.id, lesson_id=lesson_id).first()
    
    def get_or_create_chat_history(self, lesson_id):
        """Get existing chat for a lesson or create a new one"""
        from models.lessons import Chat
        return Chat.get_or_create(self.id, lesson_id)
    
    def add_chat_message(self, lesson_id, message_type, content):
        """Add a message to the chat for a lesson"""
        chat = self.get_or_create_chat_history(lesson_id)
        message = chat.add_message(message_type, content)
        return chat
    
    def clear_chat_history(self, lesson_id):
        """Clear chat for a lesson"""
        chat = self.get_chat_history(lesson_id)
        if chat:
            chat.clear_messages()
        return chat
    
    def get_all_chat_histories(self):
        """Get all chats for this user"""
        return self.chats


class CalendarEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    event_type = db.Column(db.String(50), nullable=False)  # lecture, exam, study_session, one_on_one
    location = db.Column(db.String(255))
    start_datetime = db.Column(db.DateTime, nullable=False)
    end_datetime = db.Column(db.DateTime)
    participants = db.Column(db.Text)  # JSON string of participant IDs
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    google_event_id = db.Column(db.String(128), nullable=True)  # Google Calendar event ID for sync

    def __repr__(self):
        return f"CalendarEvent('{self.title}', '{self.start_datetime}', '{self.event_type}')"

    def json(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'event_type': self.event_type,
            'location': self.location,
            'start_datetime': self.start_datetime.isoformat() if self.start_datetime else None,
            'end_datetime': self.end_datetime.isoformat() if self.end_datetime else None,
            'participants': self.participants,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }

    def to_fullcalendar_format(self):
        """Convert to FullCalendar event format"""
        return {
            'id': str(self.id) if self.id is not None else None,
            'title': self.title,
            'start': self.start_datetime.isoformat() if self.start_datetime else None,
            'end': self.end_datetime.isoformat() if self.end_datetime else None,
            'description': self.description,
            'event_type': self.event_type,
            'location': self.location,
            'participants': self.participants
        }

    @classmethod
    def get_user_events(cls, user_id, start_date=None, end_date=None, event_type=None):
        """Get events for a user with optional filtering"""
        query = cls.query.filter_by(user_id=user_id)
        
        if start_date:
            query = query.filter(cls.start_datetime >= start_date)
        if end_date:
            query = query.filter(cls.start_datetime <= end_date)
        if event_type:
            query = query.filter_by(event_type=event_type)
            
        return query.order_by(cls.start_datetime).all()

    @classmethod
    def create_event(cls, user_id, title, description, event_type, start_datetime, 
                    end_datetime=None, location=None, participants=None):
        """Create a new calendar event"""
        event = cls(
            user_id=user_id,
            title=title,
            description=description,
            event_type=event_type,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            location=location,
            participants=participants
        )
        db.session.add(event)
        db.session.commit()
        return event


class UserIdentity(db.Model):
    """One way of signing in to a user account: ("google", <Google sub>), ("dev", "dev"), ...

    A user can have several (e.g. Google plus, later, email/password); each
    (provider, subject) pair belongs to exactly one user.
    """
    __tablename__ = 'user_identity'
    __table_args__ = (db.UniqueConstraint('provider', 'subject', name='uq_user_identity_provider_subject'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    provider = db.Column(db.String(32), nullable=False)
    subject = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(255), nullable=True)  # as reported by the provider at last sign-in
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', backref=db.backref('identities', cascade='all, delete-orphan', passive_deletes=True))

    @classmethod
    def sign_in(cls, provider: str, subject: str, email: str, name: str, email_verified: bool = False) -> User:
        """Return the user for this identity, creating or linking one if needed.

        Lookup order: an existing identity; else (only if the provider verified the email)
        an existing user with that email, which gets this identity linked, e.g. a user
        created through Cognito signing in with Google for the first time; else a new user.
        """
        identity = cls.query.filter_by(provider=provider, subject=subject).first()
        if identity:
            user = identity.user
        else:
            user = User.find_by_email(email) if (email and email_verified) else None
            if user is None:
                if email and User.find_by_email(email):
                    raise ValueError(f"An account already uses {email}, and {provider} did not verify it.")
                user = User(email=email, name=name or email)
                db.session.add(user)
                db.session.flush()
            identity = cls(user_id=user.id, provider=provider, subject=subject)
            db.session.add(identity)

        identity.email = email
        identity.last_login_at = datetime.utcnow()
        if name and not user.name:
            user.name = name
        db.session.commit()
        return user


class GoogleCredential(db.Model):
    """A user's Google OAuth grant for Calendar sync (one per user).

    Stores the OAuth token set (refresh token, current access token, expiry, scopes)
    encrypted with MASTER_ENCRYPTION_KEY. The OAuth client id/secret come from settings.
    Independent of how the user signs in: dev-login users can connect Google Calendar too.
    """
    __tablename__ = 'google_credential'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, unique=True)
    google_email = db.Column(db.String(255), nullable=True)
    scopes = db.Column(db.Text, nullable=False, default='')
    encrypted_token = db.Column(db.Text, nullable=False)
    salt = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', backref=db.backref('google_credential', uselist=False,
                                                       cascade='all, delete-orphan', passive_deletes=True))

    def set_token(self, token: dict, master_key: str):
        from utils.crypto import encrypt_secret
        self.encrypted_token, self.salt = encrypt_secret(json.dumps(token), master_key)

    def get_token(self, master_key: str) -> dict:
        from utils.crypto import decrypt_secret
        return json.loads(decrypt_secret(self.encrypted_token, self.salt, master_key))
