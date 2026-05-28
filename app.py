import os
from flask import Flask, render_template, redirect, url_for, flash, request, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from datetime import datetime, date

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-me')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///volunteer.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- Models ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    accountability_partners = db.Column(db.String(500), default='')  # comma-separated usernames

    def get_partners(self):
        if not self.accountability_partners:
            return []
        return [u.strip() for u in self.accountability_partners.split(',') if u.strip()]

class Shift(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    cause = db.Column(db.String(100), nullable=False)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.String(5), nullable=False)  # HH:MM
    end_time = db.Column(db.String(5), nullable=False)
    hours = db.Column(db.Float, nullable=False)
    location = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    completed = db.Column(db.Boolean, default=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    user = db.relationship('User', backref=db.backref('shifts', lazy=True))

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    seen = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship('User', backref=db.backref('notifications', lazy=True))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------- Seed ----------
def seed_demo_data():
    if User.query.first():
        return
    # Create demo users
    alice = User(username='alice', email='alice@example.com', accountability_partners='bob,charlie')
    bob = User(username='bob', email='bob@example.com', accountability_partners='alice')
    charlie = User(username='charlie', email='charlie@example.com', accountability_partners='alice,bob')
    db.session.add_all([alice, bob, charlie])
    db.session.commit()

    # Add some sample shifts for alice
    shift1 = Shift(title='Food Bank Sorting', cause='Hunger Relief', date=date(2025, 6, 15),
                   start_time='09:00', end_time='12:00', hours=3.0, location='Downtown Food Bank',
                   description='Sort and pack food donations', user_id=alice.id, completed=False)
    shift2 = Shift(title='Beach Cleanup', cause='Environment', date=date(2025, 6, 20),
                   start_time='08:00', end_time='11:00', hours=3.0, location='Santa Monica Beach',
                   description='Pick up trash along the shore', user_id=alice.id, completed=True)
    shift3 = Shift(title='Tutoring Session', cause='Education', date=date(2025, 6, 22),
                   start_time='14:00', end_time='16:00', hours=2.0, location='Public Library',
                   description='Help high school students with math', user_id=bob.id, completed=False)
    db.session.add_all([shift1, shift2, shift3])
    db.session.commit()

    # Notify bob that alice signed up for Food Bank
    notif = Notification(user_id=bob.id, message='Your accountability partner alice signed up for "Food Bank Sorting" on June 15.')
    db.session.add(notif)
    db.session.commit()

# ---------- Routes ----------
@app.route('/')
@login_required
def index():
    shifts = Shift.query.filter_by(user_id=current_user.id).order_by(Shift.date.desc()).all()
    causes = db.session.query(Shift.cause).filter(Shift.user_id == current_user.id).distinct().all()
    causes = [c[0] for c in causes]
    return render_template('index.html', shifts=shifts, causes=causes)

@app.route('/add', methods=['POST'])
@login_required
def add_shift():
    title = request.form.get('title')
    cause = request.form.get('cause')
    date_str = request.form.get('date')
    start_time = request.form.get('start_time')
    end_time = request.form.get('end_time')
    location = request.form.get('location')
    description = request.form.get('description', '')

    if not all([title, cause, date_str, start_time, end_time, location]):
        flash('All fields except description are required.', 'danger')
        return redirect(url_for('index'))

    try:
        shift_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        # Calculate hours
        start_parts = start_time.split(':')
        end_parts = end_time.split(':')
        start_hour = int(start_parts[0]) + int(start_parts[1]) / 60
        end_hour = int(end_parts[0]) + int(end_parts[1]) / 60
        hours = round(end_hour - start_hour, 1)
        if hours <= 0:
            flash('End time must be after start time.', 'danger')
            return redirect(url_for('index'))
    except:
        flash('Invalid date or time format.', 'danger')
        return redirect(url_for('index'))

    shift = Shift(title=title, cause=cause, date=shift_date,
                  start_time=start_time, end_time=end_time, hours=hours,
                  location=location, description=description,
                  user_id=current_user.id, completed=False)
    db.session.add(shift)
    db.session.commit()

    # Notify accountability partners
    partners = current_user.get_partners()
    for partner_username in partners:
        partner = User.query.filter_by(username=partner_username).first()
        if partner:
            msg = f'Your accountability partner {current_user.username} signed up for "{title}" on {shift_date.strftime("%B %d")}.'
            notif = Notification(user_id=partner.id, message=msg)
            db.session.add(notif)
    db.session.commit()

    flash('Shift added! Your accountability partners have been notified.', 'success')
    return redirect(url_for('index'))

@app.route('/complete/<int:shift_id>')
@login_required
def complete_shift(shift_id):
    shift = Shift.query.get_or_404(shift_id)
    if shift.user_id != current_user.id:
        flash('You can only complete your own shifts.', 'danger')
        return redirect(url_for('index'))
    shift.completed = True
    db.session.commit()
    flash('Shift marked as completed!', 'success')
    return redirect(url_for('index'))

@app.route('/delete/<int:shift_id>', methods=['POST'])
@login_required
def delete_shift(shift_id):
    shift = Shift.query.get_or_404(shift_id)
    if shift.user_id != current_user.id:
        flash('You can only delete your own shifts.', 'danger')
        return redirect(url_for('index'))
    db.session.delete(shift)
    db.session.commit()
    flash('Shift deleted.', 'info')
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard():
    user = current_user
    # User's stats
    total_hours = db.session.query(db.func.sum(Shift.hours)).filter(Shift.user_id == user.id, Shift.completed == True).scalar() or 0
    total_completed = Shift.query.filter_by(user_id=user.id, completed=True).count()
    total_shifts = Shift.query.filter_by(user_id=user.id).count()
    completion_rate = round(total_completed / total_shifts * 100, 1) if total_shifts > 0 else 0
    causes_supported = db.session.query(Shift.cause).filter(Shift.user_id == user.id, Shift.completed == True).distinct().count()
    # People helped: each shift helps some number (we'll use a fixed placeholder or ask user? For demo, assume each completed shift helps 10 people)
    people_helped = total_completed * 10

    # Friends' stats (all other users)
    friends = User.query.filter(User.id != user.id).all()
    friend_stats = []
    for friend in friends:
        f_total = Shift.query.filter_by(user_id=friend.id).count()
        f_completed = Shift.query.filter_by(user_id=friend.id, completed=True).count()
        f_rate = round(f_completed / f_total * 100, 1) if f_total > 0 else 0
        f_hours = db.session.query(db.func.sum(Shift.hours)).filter(Shift.user_id == friend.id, Shift.completed == True).scalar() or 0
        friend_stats.append({
            'username': friend.username,
            'total_shifts': f_total,
            'completed': f_completed,
            'completion_rate': f_rate,
            'hours': f_hours
        })

    # Notifications
    notifications = Notification.query.filter_by(user_id=user.id, seen=False).order_by(Notification.created_at.desc()).all()

    return render_template('dashboard.html',
                           total_hours=total_hours,
                           total_completed=total_completed,
                           completion_rate=completion_rate,
                           causes_supported=causes_supported,
                           people_helped=people_helped,
                           friend_stats=friend_stats,
                           notifications=notifications)

@app.route('/mark_notifications_seen', methods=['POST'])
@login_required
def mark_notifications_seen():
    Notification.query.filter_by(user_id=current_user.id, seen=False).update({'seen': True})
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username')
        user = User.query.filter_by(username=username).first()
        if user:
            login_user(user)
            flash('Logged in successfully.', 'success')
            return redirect(url_for('index'))
        else:
            flash('User not found.', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

# ---------- Main ----------
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_demo_data()
    app.run(debug=True)
# tweak
