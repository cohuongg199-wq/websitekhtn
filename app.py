from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from functools import wraps
import os
import random
from werkzeug.utils import secure_filename
#from app_patch import normalize_subject, SUBJECT_MAPPING
import uuid
from utils.auth import register_user, login_user, get_user_by_id
from utils.database import Database
from utils.gemini_api import chat_with_gemini, process_response
from utils.gemini_api import grade_essay_with_ai ############
import json
from datetime import datetime, timedelta
from utils.gemini_api import (
    allowed_file,
    extract_text_from_docx,
    convert_to_latex_quiz,
    save_exam_to_database,
    get_exams_by_teacher,
    get_exam_by_id,
    delete_exam,
    submit_student_answer,
    get_exam_submissions,
    get_student_submissions,
    SUBJECTS_CONFIG,
    UPLOAD_FOLDER
)
app = Flask(__name__)
app.secret_key = 'your-secret-key-here-change-in-production'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=2)
app.config['SESSION_COOKIE_SECURE'] = False  # Đổi thành True nếu dùng HTTPS
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'


db = Database()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Vui lòng đăng nhập để tiếp tục', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def teacher_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Vui lòng đăng nhập', 'warning')
            return redirect(url_for('login'))
        
        user = get_user_by_id(session['user_id'])
        if not user or user['role'] != 'teacher':
            flash('Chỉ giáo viên mới có quyền truy cập trang này', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


def student_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Vui lòng đăng nhập', 'warning')
            return redirect(url_for('login'))
        
        user = get_user_by_id(session['user_id'])
        if not user or user['role'] != 'student':
            flash('Chỉ học sinh mới có quyền truy cập trang này', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function
#######################
@app.route('/teacher/create-exam-from-word', methods=['GET', 'POST'])
@login_required
@teacher_required
def create_exam_from_word():
    if request.method == 'GET':
        return render_template('teacher_create_exam_word.html',
                             subjects=SUBJECTS_CONFIG,
                             username=session.get('username'))
    
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'message': 'Khong co file duoc tai len'})
        
        file = request.files['file']
        
        if file.filename == '':
            return jsonify({'success': False, 'message': 'Khong co file nao duoc chon'})
        
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'message': 'Chi chap nhan file .doc hoac .docx'})
        
        subject = request.form.get('subject')
        time_limit = request.form.get('time_limit', type=int)
        
        if not subject or subject not in SUBJECTS_CONFIG:
            return jsonify({'success': False, 'message': 'Mon hoc khong hop le'})
        
        if not time_limit or time_limit < 5 or time_limit > 180:
            return jsonify({'success': False, 'message': 'Thoi gian phai tu 5-180 phut'})
        
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        unique_filename = f"{timestamp}_{filename}"
        file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        file.save(file_path)
        
        text_content = extract_text_from_docx(file_path)
        
        if not text_content:
            os.remove(file_path)
            return jsonify({'success': False, 'message': 'Khong the doc noi dung file Word'})
        
        if len(text_content.strip()) < 100:
            os.remove(file_path)
            return jsonify({'success': False, 'message': 'Noi dung file qua ngan, can it nhat 100 ky tu'})
        
        result = convert_to_latex_quiz(text_content, subject, time_limit)
        
        os.remove(file_path)
        
        if not result['success']:
            return jsonify(result)
        
        exam_id = save_exam_to_database(result['exam_data'], session['user_id'])
        
        return jsonify({
            'success': True,
            'exam_id': exam_id,
            'message': 'Tao de thi thanh cong',
            'exam_data': result['exam_data']
        })
    
    except Exception as e:
        print(f"Loi create_exam_from_word: {str(e)}")
        return jsonify({'success': False, 'message': f'Loi: {str(e)}'})


@app.route('/teacher/my-exams')
@login_required
@teacher_required
def teacher_my_exams():
    exams = get_exams_by_teacher(session['user_id'])
    
    for exam in exams:
        try:
            created_dt = datetime.fromisoformat(exam['created_at'])
            exam['created_at_formatted'] = created_dt.strftime('%d/%m/%Y %H:%M')
        except:
            exam['created_at_formatted'] = exam.get('created_at', 'Khong ro')
    
    return render_template('teacher_my_exams.html',
                         exams=exams,
                         subjects=SUBJECTS_CONFIG,
                         username=session.get('username'))


@app.route('/teacher/exam/<exam_id>')
@login_required
@teacher_required
def teacher_exam_detail(exam_id):
    exam = get_exam_by_id(exam_id)
    
    if not exam:
        flash('De thi khong ton tai', 'danger')
        return redirect(url_for('teacher_my_exams'))
    
    if exam['teacher_id'] != session['user_id']:
        flash('Ban khong co quyen xem de thi nay', 'danger')
        return redirect(url_for('teacher_my_exams'))
    
    try:
        created_dt = datetime.fromisoformat(exam['created_at'])
        exam['created_at_formatted'] = created_dt.strftime('%d/%m/%Y %H:%M')
    except:
        exam['created_at_formatted'] = exam.get('created_at', 'Khong ro')
    
    # FIX: Convert questions to proper format
    if exam.get('questions'):
        for q in exam['questions']:
            # Ensure each question is a dict
            if not isinstance(q, dict):
                print(f"WARNING: Question is not dict: {type(q)}")
                continue
            
            # Debug first question
            if exam['questions'].index(q) == 0:
                print("="*50)
                print("FIRST QUESTION DEBUG:")
                print(f"Type: {type(q)}")
                print(f"Keys: {q.keys() if isinstance(q, dict) else 'N/A'}")
                print(f"Data: {q}")
                print("="*50)
    
    return render_template('teacher_exam_detail.html',
                         exam=exam,
                         username=session.get('username'))


@app.route('/teacher/exam/<exam_id>/delete', methods=['POST'])
@login_required
@teacher_required
def teacher_delete_exam(exam_id):
    result = delete_exam(exam_id, session['user_id'])
    return jsonify(result)


@app.route('/teacher/exam/<exam_id>/submissions')
@login_required
@teacher_required
def teacher_exam_submissions(exam_id):
    result = get_exam_submissions(exam_id, session['user_id'])
    
    if not result['success']:
        flash(result['message'], 'danger')
        return redirect(url_for('teacher_my_exams'))
    
    exam = result['exam']
    submissions = result['submissions']
    
    from utils.auth import get_user_by_id
    
    for sub in submissions:
        student = get_user_by_id(sub['student_id'])
        sub['student_name'] = student['username'] if student else 'Khong ro'
        sub['student_email'] = student.get('email', '') if student else ''
        
        try:
            submitted_dt = datetime.fromisoformat(sub['submitted_at'])
            sub['submitted_at_formatted'] = submitted_dt.strftime('%d/%m/%Y %H:%M')
        except:
            sub['submitted_at_formatted'] = sub.get('submitted_at', 'Khong ro')
    
    return render_template('teacher_exam_submissions.html',
                         exam=exam,
                         submissions=submissions,
                         username=session.get('username'))


@app.route('/student/available-exams')
@login_required
@student_required
def student_available_exams():
    exams_file = 'data/teacher_exams.json'
    
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            import json
            all_exams = json.load(f)
        
        active_exams = [e for e in all_exams if e.get('status') == 'active']
        
        for exam in active_exams:
            from utils.auth import get_user_by_id
            teacher = get_user_by_id(exam['teacher_id'])
            exam['teacher_name'] = teacher['username'] if teacher else 'Khong ro'
            
            try:
                created_dt = datetime.fromisoformat(exam['created_at'])
                exam['created_at_formatted'] = created_dt.strftime('%d/%m/%Y %H:%M')
            except:
                exam['created_at_formatted'] = exam.get('created_at', 'Khong ro')
        
        active_exams.sort(key=lambda x: x.get('created_at', ''), reverse=True)
    
    except:
        active_exams = []
    
    return render_template('student_available_exams.html',
                         exams=active_exams,
                         subjects=SUBJECTS_CONFIG,
                         username=session.get('username'))

################


@app.route('/student/exam/<exam_id>/submit', methods=['POST'])
@login_required
@student_required
def student_submit_exam(exam_id):
    try:
        data = request.get_json()
        answers = data.get('answers', {})
        
        session_key = f'exam_start_{exam_id}'
        
        if session_key not in session:
            return jsonify({'success': False, 'message': 'Phien lam bai da het han'})
        
        exam = get_exam_by_id(exam_id)
        
        if not exam:
            return jsonify({'success': False, 'message': 'De thi khong ton tai'})
        
        start_time = datetime.fromisoformat(session[session_key])
        elapsed_seconds = (datetime.now() - start_time).total_seconds()
        time_limit_seconds = exam['time_limit'] * 60
        
        if elapsed_seconds > time_limit_seconds:
            session.pop(session_key, None)
            return jsonify({'success': False, 'message': 'Da het thoi gian lam bai'})
        
        result = submit_student_answer(exam_id, session['user_id'], answers)
        
        session.pop(session_key, None)
        session.modified = True
        
        return jsonify(result)
    
    except Exception as e:
        print(f"Loi student_submit_exam: {str(e)}")
        return jsonify({'success': False, 'message': str(e)})


@app.route('/student/my-exam-results')
@login_required
@student_required
def student_my_exam_results():
    submissions = get_student_submissions(session['user_id'])
    
    for sub in submissions:
        try:
            submitted_dt = datetime.fromisoformat(sub['submitted_at'])
            sub['submitted_at_formatted'] = submitted_dt.strftime('%d/%m/%Y %H:%M')
        except:
            sub['submitted_at_formatted'] = sub.get('submitted_at', 'Khong ro')
    
    return render_template('student_exam_results.html',
                         submissions=submissions,
                         username=session.get('username'))


@app.route('/student/exam-result/<submission_id>')
@login_required
@student_required
def student_exam_result_detail(submission_id):
    submissions_file = 'data/exam_submissions.json'
    
    try:
        with open(submissions_file, 'r', encoding='utf-8') as f:
            import json
            all_submissions = json.load(f)
        
        submission = next((s for s in all_submissions if s['id'] == submission_id), None)
        
        if not submission:
            flash('Khong tim thay ket qua', 'danger')
            return redirect(url_for('student_my_exam_results'))
        
        if submission['student_id'] != session['user_id']:
            flash('Ban khong co quyen xem ket qua nay', 'danger')
            return redirect(url_for('student_my_exam_results'))
        
        try:
            submitted_dt = datetime.fromisoformat(submission['submitted_at'])
            submission['submitted_at_formatted'] = submitted_dt.strftime('%d/%m/%Y %H:%M')
        except:
            submission['submitted_at_formatted'] = submission.get('submitted_at', 'Khong ro')
        
        return render_template('student_exam_result_detail.html',
                             submission=submission,
                             username=session.get('username'))
    
    except Exception as e:
        flash(f'Loi: {str(e)}', 'danger')
        return redirect(url_for('student_my_exam_results'))


@app.route('/api/exam/<exam_id>/check-time')
@login_required
@student_required
def re_api_check_exam_time(exam_id):
    session_key = f'exam_start_{exam_id}'
    
    if session_key not in session:
        return jsonify({
            'success': False,
            'message': 'Session khong ton tai',
            'is_expired': True,
            'remaining_time': 0
        })
    
    try:
        exam = get_exam_by_id(exam_id)
        
        if not exam:
            return jsonify({
                'success': False,
                'message': 'De thi khong ton tai',
                'is_expired': True,
                'remaining_time': 0
            })
        
        time_limit = exam.get('time_limit', 45)
        start_time = datetime.fromisoformat(session[session_key])
        elapsed_seconds = (datetime.now() - start_time).total_seconds()
        remaining_seconds = (time_limit * 60) - elapsed_seconds
        
        if remaining_seconds <= 0:
            session.pop(session_key, None)
            session.modified = True
            
            return jsonify({
                'success': True,
                'remaining_time': 0,
                'is_expired': True,
                'message': 'Het thoi gian'
            })
        
        return jsonify({
            'success': True,
            'remaining_time': int(remaining_seconds),
            'is_expired': False,
            'time_limit_minutes': time_limit
        })
    
    except Exception as e:
        print(f"Loi api_check_exam_time: {e}")
        return jsonify({
            'success': False,
            'message': str(e),
            'is_expired': True,
            'remaining_time': 0
        })
####################

@app.route('/')
def index():
    if 'user_id' in session:
        if session.get('role') == 'teacher':
            return redirect(url_for('teacher_dashboard'))
        else:
            return redirect(url_for('student_dashboard'))
    
    total_courses = len(db.get_all_courses())
    total_documents = len(db.get_all_documents())
    
    return render_template('index.html', 
                         total_courses=total_courses,
                         total_documents=total_documents)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        email = request.form.get('email', '').strip()
        
        if not username or not password or not email:
            flash('Vui lòng điền đầy đủ thông tin', 'danger')
            return render_template('register.html')
        
        result = register_user(username, password, email, role='student')
        
        if result['success']:
            flash('Đăng ký thành công! Vui lòng đăng nhập', 'success')
            return redirect(url_for('login'))
        else:
            flash(result['message'], 'danger')
            return render_template('register.html')
    
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        
        if not username or not password:
            flash('Vui lòng nhập tên đăng nhập và mật khẩu', 'danger')
            return render_template('login.html')
        
        result = login_user(username, password)
        
        if result['success']:
            session['user_id'] = result['user_id']
            session['username'] = result['username']
            session['role'] = result['role']
            
            flash(f'Chào mừng {result["username"]}!', 'success')
            
            if result['role'] == 'teacher':
                return redirect(url_for('teacher_dashboard'))
            else:
                return redirect(url_for('student_dashboard'))
        else:
            flash(result['message'], 'danger')
            return render_template('login.html')
    
    return render_template('login.html')


@app.route('/logout')
def logout():
    username = session.get('username', 'Người dùng')
    session.clear()
    flash(f'Tạm biệt {username}!', 'info')
    return redirect(url_for('index'))


@app.route('/student/dashboard')
@login_required
@student_required
def student_dashboard():
    courses = db.get_all_courses()
    my_progress = db.get_student_progress(session['user_id'])
    
    enrolled_courses = []
    for progress in my_progress:
        course = db.get_course_by_id(progress['course_id'])
        if course:
            total_lessons = len(course.get('lessons', []))
            completed_lessons = len(progress.get('completed_lessons', []))
            percentage = (completed_lessons / total_lessons * 100) if total_lessons > 0 else 0
            
            enrolled_courses.append({
                'course': course,
                'progress': progress,
                'percentage': round(percentage, 1)
            })
    
    return render_template('student_dashboard.html', 
                         courses=courses,
                         enrolled_courses=enrolled_courses,
                         username=session.get('username'))


@app.route('/teacher/dashboard')
@login_required
@teacher_required
def teacher_dashboard():
    my_courses = db.get_courses_by_teacher(session['user_id'])
    
    course_stats = []
    for course in my_courses:
        all_progress = db._load_json(db.progress_file)
        students_enrolled = len([p for p in all_progress if p['course_id'] == course['id']])
        
        course_stats.append({
            'course': course,
            'students_enrolled': students_enrolled,
            'total_lessons': len(course.get('lessons', []))
        })
    
    return render_template('teacher_dashboard.html',
                         courses=course_stats,
                         username=session.get('username'))


@app.route('/courses')
@login_required
def courses():
    all_courses = db.get_all_courses()
    
    courses_with_teacher = []
    for course in all_courses:
        teacher = get_user_by_id(course['teacher_id'])
        course['teacher_name'] = teacher['username'] if teacher else 'Unknown'
        courses_with_teacher.append(course)
    
    return render_template('courses.html', courses=courses_with_teacher)


@app.route('/course/<course_id>')
@login_required
def course_detail(course_id):
    course = db.get_course_by_id(course_id)
    
    if not course:
        flash('Khóa học không tồn tại', 'danger')
        return redirect(url_for('courses'))
    
    teacher = get_user_by_id(course['teacher_id'])
    course['teacher_name'] = teacher['username'] if teacher else 'Unknown'
    
    progress = db.get_course_progress(session['user_id'], course_id)
    completed_lessons = progress['completed_lessons'] if progress else []
    
    is_teacher = session.get('role') == 'teacher' and course['teacher_id'] == session['user_id']
    
    return render_template('course_detail.html', 
                         course=course,
                         completed_lessons=completed_lessons,
                         is_teacher=is_teacher)


@app.route('/teacher/create_course', methods=['GET', 'POST'])
@teacher_required
def create_course():
    if request.method == 'POST':
        try:
            data = request.get_json()
            
            if not data.get('title'):
                return jsonify({'success': False, 'message': 'Vui lòng nhập tên khóa học'})
            
            all_courses = db.get_all_courses()
            if any(c['title'].lower() == data['title'].lower() and c['teacher_id'] == session['user_id'] for c in all_courses):
                return jsonify({'success': False, 'message': 'Bạn đã có khóa học trùng tên này'})
            
            course_id = db.create_course(data, session['user_id'])
            
            return jsonify({'success': True, 'course_id': course_id, 'message': 'Tạo khóa học thành công'})
        
        except Exception as e:
            return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
    
    return render_template('create_course.html')


@app.route('/teacher/edit_course/<course_id>', methods=['GET', 'POST'])
@teacher_required
def edit_course(course_id):
    course = db.get_course_by_id(course_id)
    
    if not course:
        flash('Khóa học không tồn tại', 'danger')
        return redirect(url_for('teacher_dashboard'))
    
    if course['teacher_id'] != session['user_id']:
        flash('Bạn không có quyền chỉnh sửa khóa học này', 'danger')
        return redirect(url_for('teacher_dashboard'))
    
    if request.method == 'POST':
        try:
            data = request.get_json()
            success = db.update_course(course_id, data)
            
            if success:
                return jsonify({'success': True, 'message': 'Cập nhật khóa học thành công'})
            else:
                return jsonify({'success': False, 'message': 'Cập nhật thất bại'})
        
        except Exception as e:
            return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
    
    return render_template('create_course.html', course=course, edit_mode=True)


@app.route('/teacher/delete_course/<course_id>', methods=['POST'])
@teacher_required
def delete_course(course_id):
    course = db.get_course_by_id(course_id)
    
    if not course:
        return jsonify({'success': False, 'message': 'Khóa học không tồn tại'})
    
    if course['teacher_id'] != session['user_id']:
        return jsonify({'success': False, 'message': 'Bạn không có quyền xóa khóa học này'})
    
    courses = db.get_all_courses()
    courses = [c for c in courses if c['id'] != course_id]
    db._save_json(db.courses_file, courses)
    
    return jsonify({'success': True, 'message': 'Xóa khóa học thành công'})


@app.route('/exercises')
@login_required
def exercises():
    all_courses = db.get_all_courses()
    
    exercises_list = []
    for course in all_courses:
        for lesson in course.get('lessons', []):
            questions = lesson.get('questions', [])
            if questions:
                exercises_list.append({
                    'course_id': course['id'],
                    'course_title': course['title'],
                    'lesson_id': lesson['id'],
                    'lesson_title': lesson['title'],
                    'questions': questions
                })
    
    try:
        all_submissions = db._load_json(db.submissions_file) if hasattr(db, 'submissions_file') else []
    except:
        all_submissions = []
    
    my_submissions = [s for s in all_submissions if s.get('user_id') == session['user_id']]
    
    return render_template('exercises.html', 
                         exercises=exercises_list,
                         submissions=my_submissions)


@app.route('/submit_exercise', methods=['POST'])
@login_required
def submit_exercise():
    try:
        data = request.get_json()
        
        if not data.get('course_id') or not data.get('lesson_id') or not data.get('answers'):
            return jsonify({'success': False, 'message': 'Dữ liệu không đầy đủ'})
        
        submission_data = {
            'course_id': data['course_id'],
            'exercise_id': data['lesson_id'],
            'answers': data['answers'],
            'submitted_at': datetime.now().isoformat()
        }
        
        submission_id = db.save_exercise_submission(session['user_id'], submission_data)
        
        course = db.get_course_by_id(data['course_id'])
        if course:
            lesson = next((l for l in course.get('lessons', []) if l['id'] == data['lesson_id']), None)
            if lesson:
                questions = lesson.get('questions', [])
                correct = 0
                total = len(questions)
                
                for i, q in enumerate(questions):
                    user_answer = data['answers'].get(str(i), '').strip()
                    correct_answer = q.get('correct_answer', '').strip()
                    
                    if user_answer and correct_answer:
                        user_first_char = user_answer.split('.')[0].strip().upper()
                        correct_first_char = correct_answer.split('.')[0].strip().upper()
                        
                        if user_first_char == correct_first_char:
                            correct += 1
                
                score = round((correct / total * 100) if total > 0 else 0, 1)
                
                return jsonify({
                    'success': True,
                    'submission_id': submission_id,
                    'score': score,
                    'correct': correct,
                    'total': total,
                    'message': 'Nộp bài thành công'
                })
        
        return jsonify({'success': True, 'submission_id': submission_id, 'message': 'Nộp bài thành công'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
###############

@app.route('/documents')
@login_required
def documents():
    # Lấy các tham số lọc từ query string
    grade_filter = request.args.get('grade', 'all')  # 6, 7, 8, 9, hoặc all
    type_filter = request.args.get('type', 'all')    # document, lecture, exam, hoặc all
    
    docs = db.get_all_documents()
    
    if grade_filter != 'all':
        docs = [d for d in docs if d.get('grade') == grade_filter]
    if type_filter != 'all':
        docs = [d for d in docs if d.get('doc_type') == type_filter]
    
    docs_by_grade = {
        '6': [d for d in docs if d.get('grade') == '6'],
        '7': [d for d in docs if d.get('grade') == '7'],
        '8': [d for d in docs if d.get('grade') == '8'],
        '9': [d for d in docs if d.get('grade') == '9']
    }
    
    return render_template('documents.html',
                         docs_by_grade=docs_by_grade,
                         current_grade=grade_filter,
                         current_type=type_filter)

############
@app.route('/teacher/delete_document/<doc_id>', methods=['POST'])
@teacher_required
def delete_document(doc_id):
    """
    Xóa tài liệu - chỉ giáo viên mới có quyền xóa
    """
    try:
        docs = db.get_all_documents()
        doc = next((d for d in docs if d['id'] == doc_id), None)
        
        if not doc:
            return jsonify({'success': False, 'message': 'Tài liệu không tồn tại'})
        
        # Kiểm tra quyền: chỉ giáo viên tạo tài liệu mới được xóa
        if doc.get('teacher_id') != session['user_id']:
            return jsonify({'success': False, 'message': 'Bạn không có quyền xóa tài liệu này'})
        
        # Xóa file đính kèm nếu có (nếu bạn lưu file local)
        if doc.get('attachments'):
            for attachment in doc.get('attachments', []):
                try:
                    if os.path.exists(attachment.get('path', '')):
                        os.remove(attachment['path'])
                except:
                    pass
        
        # Xóa tài liệu khỏi database
        docs = [d for d in docs if d['id'] != doc_id]
        db._save_json(db.documents_file, docs)
        
        return jsonify({'success': True, 'message': 'Xóa tài liệu thành công'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})

################
@app.route('/teacher/add_document', methods=['GET', 'POST'])
@teacher_required
def add_document():
    if request.method == 'POST':
        try:
            data = request.get_json()
            
            if not data.get('title') or not data.get('url'):
                return jsonify({'success': False, 'message': 'Vui lòng nhập đầy đủ thông tin'})
            
            if not data.get('grade'):
                return jsonify({'success': False, 'message': 'Vui lòng chọn lớp học'})
            
            if not data.get('doc_type'):
                return jsonify({'success': False, 'message': 'Vui lòng chọn loại tài liệu'})
            
            if 'youtube.com' in data['url'] or 'youtu.be' in data['url']:
                data['link_type'] = 'youtube'
            elif 'drive.google.com' in data['url']:
                data['link_type'] = 'drive'
            else:
                data['link_type'] = data.get('link_type', 'other')
            
            
            data['teacher_id'] = session['user_id']
            
            doc_id = db.add_document(data)
            
            return jsonify({'success': True, 'doc_id': doc_id, 'message': 'Thêm tài liệu thành công'})
        
        except Exception as e:
            return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
    
    return render_template('add_document.html')
#################################




@app.route('/update_progress', methods=['POST'])
@login_required
def update_progress():
    try:
        data = request.get_json()
        
        if not data.get('course_id') or not data.get('lesson_id'):
            return jsonify({'success': False, 'message': 'Dữ liệu không đầy đủ'})
        
        db.update_progress(
            session['user_id'],
            data['course_id'],
            data['lesson_id'],
            data.get('completed', True),
            timestamp=datetime.now().isoformat()
        )
        
        return jsonify({'success': True, 'message': 'Cập nhật tiến độ thành công'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})


@app.route('/teacher/students_progress')
@teacher_required
def students_progress():
    teacher_courses = db.get_courses_by_teacher(session['user_id'])
    teacher_course_ids = [c['id'] for c in teacher_courses]
    
    all_progress = db._load_json(db.progress_file)
    filtered_progress = [p for p in all_progress if p['course_id'] in teacher_course_ids]
    
    progress_with_details = []
    for prog in filtered_progress:
        student = get_user_by_id(prog['user_id'])
        course = db.get_course_by_id(prog['course_id'])
        
        if student and course:
            total_lessons = len(course.get('lessons', []))
            completed = len(prog.get('completed_lessons', []))
            percentage = round((completed / total_lessons * 100) if total_lessons > 0 else 0, 1)
            
            progress_with_details.append({
                'student_name': student['username'],
                'student_email': student.get('email', ''),
                'course_title': course['title'],
                'completed': completed,
                'total': total_lessons,
                'percentage': percentage,
                'last_updated': prog.get('last_updated', 'Chưa cập nhật')
            })
    
    return render_template('student_progress.html', progress=progress_with_details)


@app.route('/teacher/view_submissions')
@teacher_required
def view_submissions():
    teacher_courses = db.get_courses_by_teacher(session['user_id'])
    teacher_course_ids = [c['id'] for c in teacher_courses]
    
    try:
        all_submissions = db._load_json(db.submissions_file) if hasattr(db, 'submissions_file') else []
    except:
        all_submissions = []
    
    filtered_submissions = [s for s in all_submissions if s.get('course_id') in teacher_course_ids]
    
    submissions_with_details = []
    for sub in filtered_submissions:
        student = get_user_by_id(sub['user_id'])
        course = db.get_course_by_id(sub.get('course_id'))
        
        if student and course:
            submissions_with_details.append({
                'student_name': student['username'],
                'course_title': course['title'],
                'exercise_id': sub.get('exercise_id'),
                'answers': sub.get('answers', {}),
                'submitted_at': sub.get('submitted_at', 'Không rõ')
            })
    
    return render_template('view_submissions.html', submissions=submissions_with_details)


@app.route('/api/course/<course_id>')
@login_required
def api_get_course(course_id):
    course = db.get_course_by_id(course_id)
    if course:
        return jsonify({'success': True, 'course': course})
    return jsonify({'success': False, 'error': 'Course not found'}), 404


@app.errorhandler(404)
def not_found(error):
    return render_template('404.html'), 404


@app.errorhandler(500)
def internal_error(error):
    return render_template('500.html'), 500



########################
#
# ============================================================================
# ROUTE 1: Trang chọn đề thi trắc nghiệm (đã sửa)
# ============================================================================
# ============================================================================
# THÊM VÀO ĐẦU FILE app.py (sau phần import)
# ============================================================================

# Danh sách môn học đầy đủ (10 môn)
SUBJECTS = {
    'toan': {'name': 'Toán', 'icon': '🔢', 'color': '#3498db'},
    'anh': {'name': 'Tiếng Anh', 'icon': '🇬🇧', 'color': '#e74c3c'},
    'li': {'name': 'Vật Lý', 'icon': '⚡', 'color': '#9b59b6'},
    'hoa': {'name': 'Hóa Học', 'icon': '🧪', 'color': '#1abc9c'},
    'sinh': {'name': 'Sinh Học', 'icon': '🧬', 'color': '#2ecc71'},
    'su': {'name': 'Lịch Sử', 'icon': '📜', 'color': '#f39c12'},
    'dia': {'name': 'Địa Lý', 'icon': '🌍', 'color': '#16a085'},
    'nguvan': {'name': 'Ngữ Văn', 'icon': '📖', 'color': '#c0392b'},
    'gdcd': {'name': 'GDCD', 'icon': '⚖️', 'color': '#8e44ad'},
    'congnghe': {'name': 'Công Nghệ', 'icon': '🔧', 'color': '#34495e'},
    'tinhoc': {'name': 'Tin Học', 'icon': '💻', 'color': '#2c3e50'}
}

def validate_subject(subject):
    """Kiểm tra môn học hợp lệ"""
    return subject in SUBJECTS

# ============================================================================
# MAPPING VÀ CHUẨN HÓA TÊN MÔN HỌC
# ============================================================================

SUBJECT_MAPPING = {
    'toán': 'toan',
    'toan': 'toan',
    'tiếng anh': 'anh',
    'tieng anh': 'anh',
    'anh': 'anh',
    'english': 'anh',
    'vật lý': 'li',
    'vat ly': 'li',
    'li': 'li',
    'ly': 'li',
    'physics': 'li',
    'hóa học': 'hoa',
    'hoa hoc': 'hoa',
    'hoa': 'hoa',
    'chemistry': 'hoa',
    'sinh học': 'sinh',
    'sinh hoc': 'sinh',
    'sinh': 'sinh',
    'sinh_hoc': 'sinh',  # ← KEY QUAN TRỌNG
    'biology': 'sinh',
    'lịch sử': 'su',
    'lich su': 'su',
    'su': 'su',
    'history': 'su',
    'địa lý': 'dia',
    'dia ly': 'dia',
    'dia': 'dia',
    'geography': 'dia',
    'ngữ văn': 'nguvan',
    'ngu van': 'nguvan',
    'nguvan': 'nguvan',
    'van': 'nguvan',
    'gdcd': 'gdcd',
    'công nghệ': 'congnghe',
    'cong nghe': 'congnghe',
    'congnghe': 'congnghe',
    'tin học': 'tinhoc',
    'tin hoc': 'tinhoc',
    'tinhoc': 'tinhoc',
    'informatics': 'tinhoc'
}

def normalize_subject(subject_input):
    """Chuẩn hóa tên môn học"""
    if not subject_input:
        return None
    
    normalized = subject_input.lower().strip()
    normalized_underscore = normalized.replace(' ', '_')
    
    result = SUBJECT_MAPPING.get(normalized) or SUBJECT_MAPPING.get(normalized_underscore)
    
    if not result and normalized in SUBJECTS:
        result = normalized
    
    return result
# ============================================================================
# ROUTE 1: Trang chọn đề thi - ĐÃ CẬP NHẬT CHO 10 MÔN
# ============================================================================
@app.route('/tracnghiem')
@login_required
@student_required
def tracnghiem():
    """
    Trang chọn đề thi - ĐÃ SỬA: Hiển thị cả đề từ giáo viên
    """
    print("========= DEBUG TRACNGHIEM =========")
    print(f"User ID: {session.get('user_id')}")
    print(f"Role: {session.get('role')}")
    print(f"Username: {session.get('username')}")
    print("====================================")
    
    try:
        all_exams = []
        
        # 1. ĐỌC ĐỀ SYSTEM (10 môn)
        for subject_code, subject_info in SUBJECTS.items():
            json_file = f'data/{subject_code}.json'
            try:
                with open(json_file, 'r', encoding='utf-8') as f:
                    exams_data = json.load(f)
                    exams = exams_data.get('exams', [])
                    
                    for exam in exams:
                        exam['subject'] = subject_code
                        exam['subject_name'] = subject_info['name']
                        exam['subject_icon'] = subject_info['icon']
                        exam['subject_color'] = subject_info['color']
                        exam['source'] = 'system'
                    
                    all_exams.extend(exams)
                    if len(exams) > 0:
                        print(f"✓ {subject_info['name']}: {len(exams)} đề (system)")
            
            except (FileNotFoundError, json.JSONDecodeError):
                continue
        
        # 2. ĐỌC ĐỀ TỪ GIÁO VIÊN
        try:
            with open('data/teacher_exams.json', 'r', encoding='utf-8') as f:
                teacher_exams = json.load(f)
                
                print(f"\n📚 Tìm thấy {len(teacher_exams)} đề từ giáo viên")
                
                for exam in teacher_exams:
                    if exam.get('status') != 'active':
                        continue
                    
                    raw_subject = exam.get('subject', '')
                    print(f"\n  - Đề: {exam.get('title')}")
                    print(f"    Subject gốc: '{raw_subject}'")
                    
                    # Chuẩn hóa môn học
                    subject_code = normalize_subject(raw_subject)
                    print(f"    → Chuẩn hóa: '{subject_code}'")
                    
                    if not subject_code or subject_code not in SUBJECTS:
                        print(f"    ✗ Không hợp lệ, bỏ qua")
                        continue
                    
                    subject_info = SUBJECTS[subject_code]
                    
                    # Convert sang format tracnghiem
                    converted_exam = {
                        'id': exam['id'],
                        'title': exam['title'],
                        'subject': subject_code,
                        'subject_name': subject_info['name'],
                        'subject_icon': subject_info['icon'],
                        'subject_color': subject_info['color'],
                        'time_limit': exam.get('time_limit', 45),
                        'questions': exam.get('questions', []),
                        'source': 'teacher',
                        'teacher_id': exam.get('teacher_id'),
                        'created_at': exam.get('created_at')
                    }
                    
                    all_exams.append(converted_exam)
                    print(f"    ✓ Đã thêm vào {subject_info['name']}")
        
        except FileNotFoundError:
            print("\n⚠️ Chưa có file teacher_exams.json")
        except json.JSONDecodeError as e:
            print(f"\n✗ Lỗi JSON: {e}")
        except Exception as e:
            print(f"\n✗ Lỗi: {e}")
            import traceback
            traceback.print_exc()
        
        # 3. NHÓM THEO MÔN
        exams_by_subject = {}
        for subject_code in SUBJECTS.keys():
            exams_by_subject[subject_code] = [
                e for e in all_exams if e['subject'] == subject_code
            ]
        
        # 4. THỐNG KÊ
        print(f"\n{'='*50}")
        print(f"📊 TỔNG KẾT:")
        print(f"  Tổng: {len(all_exams)} đề")
        for subject_code, subject_info in SUBJECTS.items():
            count = len(exams_by_subject[subject_code])
            if count > 0:
                system_count = sum(1 for e in exams_by_subject[subject_code] if e.get('source') == 'system')
                teacher_count = sum(1 for e in exams_by_subject[subject_code] if e.get('source') == 'teacher')
                print(f"  {subject_info['icon']} {subject_info['name']}: {count} đề (System: {system_count}, Teacher: {teacher_count})")
        print(f"{'='*50}\n")
        
        return render_template('tracnghiem.html', 
                             exams_by_subject=exams_by_subject,
                             subjects=SUBJECTS,
                             username=session.get('username'))
    
    except Exception as e:
        print(f"❌ ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        flash(f'Lỗi: {str(e)}', 'danger')
        return redirect(url_for('student_dashboard'))

# ============================================================================
# ROUTE 2: Trang làm bài thi - ĐÃ CẬP NHẬT
# ============================================================================
@app.route('/tracnghiem/lam-bai/<subject>/<exam_id>')
@login_required
@student_required
def lam_bai_tracnghiem(subject, exam_id):
    """
    Làm bài thi - ĐÃ SỬA: Tìm từ cả 2 nguồn + chuẩn hóa format
    """
    if not validate_subject(subject):
        flash('Môn học không hợp lệ', 'danger')
        return redirect(url_for('tracnghiem'))
    
    subject_info = SUBJECTS[subject]
    exam = None
    exam_source = None
    
    # Tìm trong file system trước
    json_file = f'data/{subject}.json'
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            exams_data = json.load(f)
            exam = next((e for e in exams_data.get('exams', []) if e['id'] == exam_id), None)
            if exam:
                exam_source = 'system'
                print(f"✓ Tìm thấy đề trong {json_file}")
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    
    # Nếu không có, tìm trong teacher_exams
    if not exam:
        try:
            with open('data/teacher_exams.json', 'r', encoding='utf-8') as f:
                teacher_exams = json.load(f)
                exam = next((e for e in teacher_exams if e['id'] == exam_id), None)
                if exam:
                    exam_source = 'teacher'
                    print(f"✓ Tìm thấy đề trong teacher_exams.json")
                    
                    # ========== CHUẨN HÓA FORMAT CHO ĐỀ TỪ GIÁO VIÊN ==========
                    print("🔧 Đang chuẩn hóa format câu hỏi...")
                    for question in exam.get('questions', []):
                        # Kiểm tra nếu options là list (format từ Word)
                        if isinstance(question.get('options'), list):
                            # Convert list sang dict
                            options_list = question['options']
                            options_dict = {}
                            
                            for option in options_list:
                                # Option dạng "A. Đáp án" hoặc "A: Đáp án"
                                if isinstance(option, str) and len(option) > 2:
                                    # Tách key (A, B, C, D) và value
                                    if '. ' in option:
                                        key, value = option.split('. ', 1)
                                    elif ': ' in option:
                                        key, value = option.split(': ', 1)
                                    else:
                                        # Fallback: lấy ký tự đầu làm key
                                        key = option[0]
                                        value = option[2:].strip() if len(option) > 2 else option
                                    
                                    options_dict[key.strip().upper()] = value.strip()
                            
                            # Ghi đè options bằng dict
                            question['options'] = options_dict
                            print(f"  ✓ Câu {question.get('number')}: {len(options_dict)} đáp án")
        
        except (FileNotFoundError, json.JSONDecodeError) as e:
            print(f"✗ Lỗi đọc teacher_exams: {e}")
        except Exception as e:
            print(f"✗ Lỗi không xác định: {e}")
            import traceback
            traceback.print_exc()
    
    if not exam:
        flash('Đề thi không tồn tại', 'danger')
        return redirect(url_for('tracnghiem'))
    
    print(f"\n{'='*50}")
    print(f"📝 THÔNG TIN ĐỀ THI:")
    print(f"  ID: {exam_id}")
    print(f"  Tiêu đề: {exam.get('title')}")
    print(f"  Nguồn: {exam_source}")
    print(f"  Số câu: {len(exam.get('questions', []))}")
    if exam.get('questions'):
        first_q = exam['questions'][0]
        print(f"  Options type: {type(first_q.get('options'))}")
        if isinstance(first_q.get('options'), dict):
            print(f"  Options keys: {list(first_q['options'].keys())}")
    print(f"{'='*50}\n")
    
    time_limit = exam.get('time_limit', 15)
    
    if not isinstance(time_limit, (int, float)) or time_limit <= 0:
        time_limit = 15
    
    session_key = f'exam_start_{subject}_{exam_id}'
    reset_param = request.args.get('reset', 'no')
    
    if not session.permanent:
        session.permanent = True
        session.modified = True
    
    should_create_new_session = False
    remaining_time = time_limit * 60
    
    if reset_param == 'yes':
        should_create_new_session = True
    elif session_key not in session:
        should_create_new_session = True
    else:
        try:
            start_time_str = session.get(session_key)
            if not start_time_str or not isinstance(start_time_str, str):
                raise ValueError("Invalid start_time format")
            
            start_time = datetime.fromisoformat(start_time_str)
            elapsed_seconds = (datetime.now() - start_time).total_seconds()
            
            if elapsed_seconds < 0 or elapsed_seconds > (time_limit * 60 * 2):
                should_create_new_session = True
            else:
                remaining_time = (time_limit * 60) - elapsed_seconds
                
                if remaining_time <= 0:
                    flash('Hết thời gian!', 'warning')
                    session.pop(session_key, None)
                    session.modified = True
                    return redirect(url_for('tracnghiem'))
        except:
            should_create_new_session = True
    
    if should_create_new_session:
        session[session_key] = datetime.now().isoformat()
        session.permanent = True
        session.modified = True
        remaining_time = time_limit * 60
    
    remaining_time = max(1, min(remaining_time, time_limit * 60))
    
    return render_template('baitap.html',
                         exam=exam,
                         subject=subject,
                         subject_name=subject_info['name'],
                         subject_icon=subject_info['icon'],
                         subject_color=subject_info['color'],
                         time_limit=time_limit,
                         remaining_time=int(remaining_time),
                         username=session.get('username'))

# ============================================================================
# ROUTE 3: API kiểm tra thời gian - ĐÃ CẬP NHẬT
# ============================================================================
@app.route('/api/tracnghiem/check-time/<subject>/<exam_id>')
@login_required
@student_required
def api_check_exam_time(subject, exam_id):
    """
    API kiểm tra thời gian còn lại - Hỗ trợ 10 môn
    """
    if not validate_subject(subject):
        return jsonify({
            'success': False,
            'message': 'Môn học không hợp lệ',
            'is_expired': True,
            'remaining_time': 0
        })
    
    session_key = f'exam_start_{subject}_{exam_id}'
    
    if session_key not in session:
        return jsonify({
            'success': False,
            'message': 'Session không tồn tại',
            'is_expired': True,
            'remaining_time': 0
        })
    
    try:
        json_file = f'data/{subject}.json'
        with open(json_file, 'r', encoding='utf-8') as f:
            exams_data = json.load(f)
            exams = exams_data.get('exams', [])
            exam = next((e for e in exams if e['id'] == exam_id), None)
            
            if not exam:
                return jsonify({
                    'success': False,
                    'message': 'Đề thi không tồn tại',
                    'is_expired': True,
                    'remaining_time': 0
                })
            
            time_limit = exam.get('time_limit', 15)
        
        start_time = datetime.fromisoformat(session[session_key])
        elapsed_seconds = (datetime.now() - start_time).total_seconds()
        remaining_seconds = (time_limit * 60) - elapsed_seconds
        
        if remaining_seconds <= 0:
            session.pop(session_key, None)
            session.modified = True
            
            return jsonify({
                'success': True,
                'remaining_time': 0,
                'is_expired': True,
                'message': 'Hết thời gian'
            })
        
        return jsonify({
            'success': True,
            'remaining_time': int(remaining_seconds),
            'is_expired': False,
            'time_limit_minutes': time_limit
        })
    
    except (ValueError, KeyError, TypeError) as e:
        print(f"Error in api_check_exam_time: {e}")
        return jsonify({
            'success': False,
            'message': f'Lỗi session: {str(e)}',
            'is_expired': True,
            'remaining_time': 0
        })
    
    except Exception as e:
        print(f"Unexpected error in api_check_exam_time: {e}")
        return jsonify({
            'success': False,
            'message': f'Lỗi: {str(e)}',
            'is_expired': True,
            'remaining_time': 0
        })


# ============================================================================
# ROUTE 4: Nộp bài thi -  ĐÃ TÍCH HỢP AI GEMINI 
# ============================================================================
@app.route('/tracnghiem/nop-bai', methods=['POST'])
@login_required
@student_required
def nop_bai_tracnghiem():
    """
    Nộp bài - ĐÃ SỬA HOÀN CHỈNH
    - Hỗ trợ cả đề từ giáo viên và hệ thống
    - Xử lý đúng format options (dict/list)
    - Tích hợp AI phân tích
    - Clean data trước khi lưu JSON
    """
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'success': False, 'message': 'Không nhận được dữ liệu'}), 400
        
        subject = data.get('subject')
        exam_id = data.get('exam_id')
        answers = data.get('answers', {})
        essays = data.get('essays', {})
        
        # Validate
        if not subject or not exam_id:
            return jsonify({'success': False, 'message': 'Thiếu thông tin đề thi'}), 400
        
        if not validate_subject(subject):
            return jsonify({'success': False, 'message': 'Môn học không hợp lệ'}), 400
        
        # Kiểm tra session
        session_key = f'exam_start_{subject}_{exam_id}'
        if session_key not in session:
            return jsonify({'success': False, 'message': '⚠️ Session đã hết hạn'}), 403
        
        # ========== TÌM ĐỀ THI TỪ CẢ 2 NGUỒN ==========
        exam = None
        exam_source = None
        
        # 1. Tìm trong file system trước
        json_file = f'data/{subject}.json'
        try:
            with open(json_file, 'r', encoding='utf-8') as f:
                exams_data = json.load(f)
                exam = next((e for e in exams_data.get('exams', []) if e['id'] == exam_id), None)
                if exam:
                    exam_source = 'system'
                    print(f"✓ Tìm thấy đề trong {json_file}")
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        
        # 2. Nếu không có, tìm trong teacher_exams
        if not exam:
            try:
                with open('data/teacher_exams.json', 'r', encoding='utf-8') as f:
                    teacher_exams = json.load(f)
                    exam = next((e for e in teacher_exams if e['id'] == exam_id), None)
                    if exam:
                        exam_source = 'teacher'
                        print(f"✓ Tìm thấy đề trong teacher_exams.json")
            except (FileNotFoundError, json.JSONDecodeError):
                pass
        
        if not exam:
            return jsonify({'success': False, 'message': 'Không tìm thấy đề thi'}), 404
        
        print(f"\n{'='*50}")
        print(f"📝 NỘP BÀI:")
        print(f"  Đề: {exam.get('title')}")
        print(f"  Nguồn: {exam_source}")
        print(f"  Số câu trả lời: {len(answers)}")
        print(f"{'='*50}\n")
        
        # Kiểm tra thời gian
        time_limit = exam.get('time_limit', 15)
        try:
            start_time = datetime.fromisoformat(session[session_key])
            elapsed_seconds = (datetime.now() - start_time).total_seconds()
            
            if elapsed_seconds > (time_limit * 60):
                session.pop(session_key, None)
                return jsonify({'success': False, 'message': '⏰ Hết thời gian!'}), 403
        except Exception as e:
            print(f"Lỗi kiểm tra thời gian: {e}")
            return jsonify({'success': False, 'message': 'Session không hợp lệ'}), 403
        
        # ========== LẤY CẤU HÌNH CHẤM ĐIỂM ==========
        scoring_config = exam.get('scoring_config', {})
        
        if not scoring_config:
            scoring_config = {
                'multiple_choice': {'weight_percent': 100, 'points': 10}
            }
        
        mc_weight = scoring_config.get('multiple_choice', {}).get('weight_percent', 100) / 100
        essay_weight = scoring_config.get('essay', {}).get('weight_percent', 0) / 100
        
        # ========== KẾT QUẢ ==========
        result = {
            'multiple_choice': None,
            'essay': None,
            'total_score': 0,
            'wrong_answers': []
        }
        
        # ========== CHẤM PHẦN TRẮC NGHIỆM ==========
        # Lấy danh sách câu hỏi
        questions = exam.get('questions', [])
        
        # Nếu đề có sections
        sections = exam.get('sections', [])
        if sections:
            mc_section = next((s for s in sections if s['type'] == 'multiple_choice'), None)
            if mc_section:
                questions = mc_section.get('questions', [])
        
        if questions:
            correct_count = 0
            
            for q in questions:
                q_id = str(q.get('id', ''))
                user_answer = answers.get(q_id, '').strip().upper()
                
                # Lấy correct_answer
                correct_answer = str(q.get('correct_answer', '')).strip().upper()
                
                # Nếu correct_answer dạng "C. Đáp án", chỉ lấy "C"
                if '.' in correct_answer:
                    correct_answer = correct_answer.split('.')[0].strip()
                
                # So sánh đáp án
                is_correct = (user_answer == correct_answer)
                
                if is_correct:
                    correct_count += 1
                else:
                    # Lấy text của đáp án đúng
                    correct_text = ''
                    options = q.get('options')
                    
                    if isinstance(options, dict):
                        # Options dạng dict: {"A": "Đáp án", "B": "Đáp án"}
                        correct_text = options.get(correct_answer, '')
                    elif isinstance(options, list):
                        # Options dạng list: ["A. Đáp án", "B. Đáp án"]
                        for opt in options:
                            opt_str = str(opt)
                            if opt_str.startswith(f"{correct_answer}.") or opt_str.startswith(f"{correct_answer}:"):
                                if '.' in opt_str:
                                    correct_text = opt_str.split('.', 1)[1].strip()
                                elif ':' in opt_str:
                                    correct_text = opt_str.split(':', 1)[1].strip()
                                break
                    
                    # Thêm vào danh sách câu sai
                    result['wrong_answers'].append({
                        'question_number': q.get('number', '?'),
                        'question_text': q.get('question', ''),
                        'user_answer': user_answer if user_answer else 'Không trả lời',
                        'correct_answer': correct_answer,
                        'correct_text': correct_text,
                        'explanation': q.get('explanation', '')
                    })
            
            total_mc = len(questions)
            mc_percentage = (correct_count / total_mc) if total_mc > 0 else 0
            mc_score = mc_percentage * 10 * mc_weight
            
            result['multiple_choice'] = {
                'correct_count': correct_count,
                'total_questions': total_mc,
                'percentage': round(mc_percentage * 100, 1),
                'raw_score': round(mc_score, 2),
                'weight': round(mc_weight * 100, 1)
            }
            
            print(f"  ✓ Trắc nghiệm: {correct_count}/{total_mc} đúng = {mc_score:.2f} điểm")
        
        # ========== CHẤM PHẦN TỰ LUẬN (NẾU CÓ) ==========
        essay_section = None
        if sections:
            essay_section = next((s for s in sections if s['type'] == 'essay'), None)
        
        if essay_section and essay_weight > 0:
            essay_questions = essay_section.get('questions', [])
            essay_results = []
            total_essay_score = 0
            
            for q in essay_questions:
                q_id = str(q.get('id', ''))
                user_essay = essays.get(q_id, '').strip()
                
                word_count = len(user_essay.split()) if user_essay else 0
                min_words = q.get('min_words', 0)
                max_words = q.get('max_words', 999999)
                
                if word_count < min_words:
                    essay_results.append({
                        'question_number': q.get('number'),
                        'question': q.get('question'),
                        'score': 0,
                        'max_score': q.get('points', 0),
                        'feedback': f'Bài viết quá ngắn ({word_count}/{min_words} từ)',
                        'word_count': word_count
                    })
                    continue
                
                if word_count > max_words:
                    essay_results.append({
                        'question_number': q.get('number'),
                        'question': q.get('question'),
                        'score': 0,
                        'max_score': q.get('points', 0),
                        'feedback': f'Bài viết quá dài ({word_count}/{max_words} từ)',
                        'word_count': word_count
                    })
                    continue
                
                # Chấm bằng AI nếu bật
                if scoring_config.get('essay', {}).get('ai_grading', False):
                    try:
                        from utils.gemini_api import grade_essay_with_ai
                        
                        ai_feedback = grade_essay_with_ai(user_essay, q, subject)
                        
                        rubric = q.get('grading_rubric', {})
                        essay_score = 0
                        max_points = q.get('points', 0)
                        details = {}
                        
                        for criterion, config in rubric.items():
                            weight = config.get('weight_percent', 0) / 100
                            criterion_score = ai_feedback.get(criterion, {}).get('score', 5)
                            weighted = (criterion_score / 10) * max_points * weight
                            essay_score += weighted
                            
                            details[criterion] = {
                                'score': criterion_score,
                                'weighted_score': round(weighted, 2),
                                'feedback': ai_feedback.get(criterion, {}).get('feedback', '')
                            }
                        
                        total_essay_score += essay_score
                        
                        essay_results.append({
                            'question_number': q.get('number'),
                            'question': q.get('question'),
                            'user_answer': user_essay,
                            'score': round(essay_score, 2),
                            'max_score': max_points,
                            'word_count': word_count,
                            'feedback': ai_feedback.get('overall_feedback', ''),
                            'details': details
                        })
                    
                    except Exception as e:
                        print(f"❌ Lỗi chấm AI: {e}")
                        max_points = q.get('points', 0)
                        default_score = max_points * 0.5
                        total_essay_score += default_score
                        
                        essay_results.append({
                            'question_number': q.get('number'),
                            'question': q.get('question'),
                            'score': round(default_score, 2),
                            'max_score': max_points,
                            'feedback': 'Lỗi hệ thống chấm bài',
                            'word_count': word_count
                        })
                else:
                    # Không dùng AI, cho điểm mặc định
                    max_points = q.get('points', 0)
                    default_score = max_points * 0.7
                    total_essay_score += default_score
                    
                    essay_results.append({
                        'question_number': q.get('number'),
                        'question': q.get('question'),
                        'user_answer': user_essay,
                        'score': round(default_score, 2),
                        'max_score': max_points,
                        'word_count': word_count,
                        'feedback': 'Bài làm đã được nộp (chưa chấm chi tiết)'
                    })
            
            # Tính điểm tự luận
            max_essay_points = sum(q.get('points', 0) for q in essay_questions)
            essay_percentage = (total_essay_score / max_essay_points) if max_essay_points > 0 else 0
            essay_weighted = essay_percentage * 10 * essay_weight
            
            result['essay'] = {
                'total_score': round(total_essay_score, 2),
                'max_score': max_essay_points,
                'percentage': round(essay_percentage * 100, 1),
                'weighted_score': round(essay_weighted, 2),
                'weight': round(essay_weight * 100, 1),
                'results': essay_results
            }
            
            print(f"  ✓ Tự luận: {total_essay_score:.2f}/{max_essay_points} = {essay_weighted:.2f} điểm")
        
        # ========== TỔNG ĐIỂM ==========
        mc_final = result['multiple_choice']['raw_score'] if result.get('multiple_choice') else 0
        essay_final = result['essay']['weighted_score'] if result.get('essay') else 0
        result['total_score'] = round(mc_final + essay_final, 2)
        
        print(f"  🎯 TỔNG ĐIỂM: {result['total_score']}/10")
        
        # ========== XÓA SESSION ==========
        session.pop(session_key, None)
        session.modified = True
        
        # ========== TẠO PHÂN TÍCH AI (NẾU CÓ CÂU SAI) ==========
        ai_analysis = None
        
        if result.get('wrong_answers') and len(result['wrong_answers']) > 0:
            try:
                print("🤖 Đang tạo phân tích AI...")
                from utils.gemini_api import analyze_exam_results
                
                subject_info = SUBJECTS.get(subject, {})
                
                analysis_data = {
                    'subject': subject,
                    'subject_name': subject_info.get('name', subject),
                    'exam_title': exam.get('title', ''),
                    'total_score': result['total_score'],
                    'correct_count': result['multiple_choice']['correct_count'] if result.get('multiple_choice') else 0,
                    'total_questions': result['multiple_choice']['total_questions'] if result.get('multiple_choice') else 0,
                    'wrong_answers': result['wrong_answers']
                }
                
                ai_analysis = analyze_exam_results(analysis_data)
                
                if ai_analysis:
                    print("✅ Đã tạo phân tích AI")
                else:
                    print("⚠️ Không thể tạo phân tích AI")
                    
            except Exception as e:
                print(f"❌ Lỗi AI: {e}")
                ai_analysis = None
        else:
            print("⚠️ Không có câu sai, bỏ qua phân tích AI")
        
        # ========== LƯU KẾT QUẢ ==========
        results_file = 'data/exam_results.json'
        os.makedirs('data', exist_ok=True)
        
        try:
            with open(results_file, 'r', encoding='utf-8') as f:
                all_results = json.load(f)
        except:
            all_results = []
        
        subject_info = SUBJECTS.get(subject, {})
        
        # Tạo object kết quả - ĐẢM BẢO KHÔNG CÓ UNDEFINED
        new_result = {
            'user_id': session.get('user_id'),
            'username': session.get('username', 'Unknown'),
            'subject': subject,
            'subject_name': subject_info.get('name', subject),
            'subject_icon': subject_info.get('icon', '📚'),
            'subject_color': subject_info.get('color', '#95a5a6'),
            'exam_id': exam_id,
            'exam_title': exam.get('title', ''),
            'result': {
                'multiple_choice': result.get('multiple_choice'),
                'essay': result.get('essay'),
                'total_score': result.get('total_score', 0),
                'wrong_answers': result.get('wrong_answers', [])
            },
            'ai_analysis': ai_analysis,  # None nếu không có
            'submitted_at': datetime.now().strftime('%d/%m/%Y %H:%M:%S')
        }
        
        all_results.append(new_result)
        
        # Lưu file
        try:
            with open(results_file, 'w', encoding='utf-8') as f:
                json.dump(all_results, f, ensure_ascii=False, indent=2)
            print(f"✅ Đã lưu kết quả vào {results_file}")
        except Exception as e:
            print(f"❌ Lỗi lưu file: {e}")
            # Vẫn trả về success cho user
        
        print(f"{'='*50}\n")
        
        return jsonify({
            'success': True,
            'result': result,
            'message': 'Nộp bài thành công'
        })
    
    except FileNotFoundError as e:
        print(f"❌ FileNotFoundError: {e}")
        return jsonify({'success': False, 'message': 'Không tìm thấy file đề thi'}), 404
    except json.JSONDecodeError as e:
        print(f"❌ JSONDecodeError: {e}")
        return jsonify({'success': False, 'message': 'Lỗi định dạng dữ liệu'}), 500
    except Exception as e:
        print(f"❌ ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'}), 500

# ============================================================================
# ROUTE 5: Lịch sử làm bài - ĐÃ CẬP NHẬT
# ============================================================================
@app.route('/tracnghiem/lich-su')
@login_required
@student_required
def lich_su_tracnghiem():
    """
    Hiển thị lịch sử làm bài - ĐÃ SỬA: Clean dữ liệu trước khi render
    """
    try:
        user_id = session.get('user_id')
        results_file = 'data/exam_results.json'
        
        # Đọc file kết quả
        try:
            with open(results_file, 'r', encoding='utf-8') as f:
                all_results = json.load(f)
        except FileNotFoundError:
            all_results = []
            print("⚠️ File exam_results.json không tồn tại")
        except json.JSONDecodeError as e:
            print(f"❌ Lỗi đọc exam_results.json: {e}")
            all_results = []
        
        # Lọc kết quả của user
        user_results = [r for r in all_results if r.get('user_id') == user_id]
        
        # ========== CLEAN DỮ LIỆU TRƯỚC KHI RENDER ==========
        def clean_undefined(obj):
            """Loại bỏ tất cả Undefined trong object"""
            if isinstance(obj, dict):
                cleaned = {}
                for key, value in obj.items():
                    # Bỏ qua nếu value là Undefined
                    if value is None or str(type(value)) == "<class 'jinja2.utils.Undefined'>":
                        continue
                    cleaned_value = clean_undefined(value)
                    if cleaned_value is not None:
                        cleaned[key] = cleaned_value
                return cleaned if cleaned else None
            elif isinstance(obj, list):
                cleaned = []
                for item in obj:
                    if item is None or str(type(item)) == "<class 'jinja2.utils.Undefined'>":
                        continue
                    cleaned_item = clean_undefined(item)
                    if cleaned_item is not None:
                        cleaned.append(cleaned_item)
                return cleaned
            elif obj is None or str(type(obj)) == "<class 'jinja2.utils.Undefined'>":
                return None
            else:
                return obj
        
        # Clean tất cả kết quả
        cleaned_results = []
        for result in user_results:
            try:
                cleaned = clean_undefined(result)
                if cleaned:
                    # Đảm bảo có các field cần thiết
                    cleaned.setdefault('exam_title', 'Không rõ')
                    cleaned.setdefault('subject', 'unknown')
                    cleaned.setdefault('subject_name', 'Không rõ')
                    cleaned.setdefault('subject_icon', '📚')
                    cleaned.setdefault('subject_color', '#95a5a6')
                    cleaned.setdefault('submitted_at', 'Không rõ')
                    
                    # Xử lý result nested
                    if 'result' in cleaned:
                        result_data = cleaned['result']
                        if isinstance(result_data, dict):
                            # Lấy điểm
                            cleaned['score'] = result_data.get('total_score', 0)
                            
                            # Lấy số câu đúng/tổng
                            mc_data = result_data.get('multiple_choice')
                            if mc_data and isinstance(mc_data, dict):
                                cleaned['correct_count'] = mc_data.get('correct_count', 0)
                                cleaned['total_questions'] = mc_data.get('total_questions', 0)
                            else:
                                cleaned['correct_count'] = 0
                                cleaned['total_questions'] = 0
                        else:
                            cleaned['score'] = 0
                            cleaned['correct_count'] = 0
                            cleaned['total_questions'] = 0
                    else:
                        cleaned['score'] = 0
                        cleaned['correct_count'] = 0
                        cleaned['total_questions'] = 0
                    
                    cleaned_results.append(cleaned)
            except Exception as e:
                print(f"⚠️ Lỗi khi clean result: {e}")
                continue
        
        # Sắp xếp theo thời gian
        cleaned_results.sort(key=lambda x: x.get('submitted_at', ''), reverse=True)
        
        # Thêm tên môn học và icon nếu thiếu
        for result in cleaned_results:
            subject = result.get('subject', '')
            if subject in SUBJECTS:
                subject_info = SUBJECTS[subject]
                result['subject_name'] = subject_info['name']
                result['subject_icon'] = subject_info['icon']
                result['subject_color'] = subject_info.get('color', '#95a5a6')
        
        print(f"\n{'='*50}")
        print(f"📚 LỊCH SỬ LÀM BÀI:")
        print(f"  User: {user_id}")
        print(f"  Tổng số lần làm: {len(cleaned_results)}")
        print(f"{'='*50}\n")
        
        return render_template('lichsu_tracnghiem.html', 
                             results=cleaned_results,
                             username=session.get('username'))
    
    except Exception as e:
        print(f"❌ ERROR in lich_su_tracnghiem: {str(e)}")
        import traceback
        traceback.print_exc()
        flash(f'Lỗi khi tải lịch sử: {str(e)}', 'danger')
        return redirect(url_for('tracnghiem'))


# ============================================================================
# ROUTE 6: Reset session - GIỮ NGUYÊN
# ============================================================================
@app.route('/tracnghiem/reset/<subject>/<exam_id>')
@login_required
@student_required
def reset_exam_session(subject, exam_id):
    """
    Reset session để làm lại bài thi
    """
    if not validate_subject(subject):
        flash('Môn học không hợp lệ', 'danger')
        return redirect(url_for('tracnghiem'))
    
    session_key = f'exam_start_{subject}_{exam_id}'
    
    if session_key in session:
        session.pop(session_key)
        session.modified = True
        flash('Đã reset bài thi. Bạn có thể làm lại từ đầu!', 'success')
    
    return redirect(url_for('lam_bai_tracnghiem', subject=subject, exam_id=exam_id, reset='yes'))


# ============================================================================
# ROUTE 7: Xem kết quả - ⭐ ĐÃ TÍCH HỢP HIỂN THỊ AI ANALYSIS ⭐
# ============================================================================
@app.route('/tracnghiem/ket-qua/<subject>/<exam_id>')
@login_required
@student_required
def ket_qua_tracnghiem(subject, exam_id):
    """
    Hiển thị kết quả bài làm
    """
    try:
        if not validate_subject(subject):
            flash('Môn học không hợp lệ', 'danger')
            return redirect(url_for('tracnghiem'))
        
        user_id = session.get('user_id')
        results_file = 'data/exam_results.json'
        
        # Đọc kết quả
        try:
            with open(results_file, 'r', encoding='utf-8') as f:
                all_results = json.load(f)
        except FileNotFoundError:
            flash('Không tìm thấy kết quả bài làm', 'warning')
            return redirect(url_for('tracnghiem'))
        
        # Tìm kết quả của user
        matching_results = [
            r for r in all_results 
            if r.get('user_id') == user_id 
            and r.get('subject') == subject
            and r.get('exam_id') == exam_id
        ]
        
        if not matching_results:
            flash('Không tìm thấy kết quả bài làm', 'warning')
            return redirect(url_for('tracnghiem'))
        
        # Lấy lần làm gần nhất
        result_data = matching_results[-1]
        
        # Lấy thông tin môn học
        subject_info = SUBJECTS.get(subject, {'name': subject, 'icon': '📚', 'color': '#95a5a6'})
        
        # Lấy kết quả thực tế
        actual_result = result_data.get('result', {})
        
        # An toàn khi lấy dữ liệu
        mc_data = actual_result.get('multiple_choice')
        if mc_data:
            correct_count = mc_data.get('correct_count', 0)
            total_questions = mc_data.get('total_questions', 0)
        else:
            correct_count = 0
            total_questions = 0
        
        # Tạo object result cho template
        template_result = {
            'score': actual_result.get('total_score', 0),
            'correct_count': correct_count,
            'total_questions': total_questions,
            'wrong_answers': actual_result.get('wrong_answers', []),
            'subject': subject,
            'subject_name': subject_info['name'],
            'subject_icon': subject_info['icon'],
            'subject_color': subject_info['color'],
            'exam_id': exam_id,
            'exam_title': result_data.get('exam_title', ''),
            'submitted_at': result_data.get('submitted_at', '')
        }
        
        # Lấy phân tích AI (có thể None)
        ai_analysis = result_data.get('ai_analysis')
        
        # Debug log
        print(f"\n{'='*50}")
        print(f"📊 HIỂN THỊ KẾT QUẢ:")
        print(f"  User: {user_id}")
        print(f"  Exam: {exam_id}")
        print(f"  Score: {template_result['score']}/10")
        print(f"  Correct: {correct_count}/{total_questions}")
        print(f"  Wrong answers: {len(template_result['wrong_answers'])}")
        print(f"  Has AI analysis: {ai_analysis is not None}")
        print(f"{'='*50}\n")
        
        return render_template('ketqua.html', 
                             result=template_result,
                             ai_analysis=ai_analysis,
                             username=session.get('username'))
    
    except Exception as e:
        print(f"❌ ERROR in ket_qua_tracnghiem: {str(e)}")
        import traceback
        traceback.print_exc()
        flash(f'Lỗi khi hiển thị kết quả: {str(e)}', 'danger')
        return redirect(url_for('tracnghiem'))
##############


UPLOAD_FOLDER = 'static/uploads/forum'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'pdf', 'doc', 'docx', 'txt', 'zip', 'rar'}
MAX_FILE_SIZE = 10 * 1024 * 1024

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/forum')
@login_required
def forum():
    search_query = request.args.get('search', '').strip()
    filter_type = request.args.get('filter', 'all')
    
    if search_query:
        posts = db.search_forum_posts(search_query)
    elif filter_type == 'my_posts':
        posts = db.get_forum_posts_by_user(session['user_id'])
    else:
        posts = db.get_all_forum_posts()
    
    for post in posts:
        post['created_at_formatted'] = format_datetime(post['created_at'])
        if post.get('updated_at'):
            post['updated_at_formatted'] = format_datetime(post['updated_at'])
    
    return render_template('forum.html', 
                         posts=posts,
                         search_query=search_query,
                         filter_type=filter_type,
                         username=session.get('username'))


@app.route('/forum/post/<post_id>')
@login_required
def forum_post_detail(post_id):
    post = db.get_forum_post_by_id(post_id)
    
    if not post:
        flash('Bài viết không tồn tại', 'danger')
        return redirect(url_for('forum'))
    
    db.increment_post_views(post_id)
    
    comments = db.get_comments_by_post(post_id)
    
    post['created_at_formatted'] = format_datetime(post['created_at'])
    if post.get('updated_at'):
        post['updated_at_formatted'] = format_datetime(post['updated_at'])
    
    for comment in comments:
        comment['created_at_formatted'] = format_datetime(comment['created_at'])
    
    is_author = post['author_id'] == session['user_id']
    
    return render_template('forum_post_detail.html',
                         post=post,
                         comments=comments,
                         is_author=is_author,
                         username=session.get('username'))


@app.route('/forum/create', methods=['GET', 'POST'])
@login_required
def forum_create_post():
    if request.method == 'POST':
        try:
            title = request.form.get('title', '').strip()
            content = request.form.get('content', '').strip()
            tags_str = request.form.get('tags', '').strip()
            
            if not title or not content:
                return jsonify({'success': False, 'message': 'Vui lòng nhập đầy đủ tiêu đề và nội dung'})
            
            tags = [tag.strip() for tag in tags_str.split(',') if tag.strip()] if tags_str else []
            
            attachments = []
            if 'files' in request.files:
                files = request.files.getlist('files')
                for file in files:
                    if file and file.filename and allowed_file(file.filename):
                        filename = secure_filename(file.filename)
                        unique_filename = f"{uuid.uuid4().hex[:8]}_{filename}"
                        
                        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
                        file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
                        file.save(file_path)
                        
                        file_size = os.path.getsize(file_path)
                        
                        file_ext = filename.rsplit('.', 1)[1].lower()
                        file_type = 'image' if file_ext in {'png', 'jpg', 'jpeg', 'gif'} else 'file'
                        
                        attachments.append({
                            'type': file_type,
                            'filename': filename,
                            'path': file_path.replace('\\', '/'),
                            'size': file_size
                        })
            
            user = get_user_by_id(session['user_id'])
            
            post_data = {
                'title': title,
                'content': content,
                'author_id': session['user_id'],
                'author_name': session.get('username', 'Unknown'),
                'author_role': user.get('role', 'student') if user else 'student',
                'attachments': attachments,
                'tags': tags
            }
            
            post_id = db.create_forum_post(post_data)
            
            return jsonify({'success': True, 'post_id': post_id, 'message': 'Tạo bài viết thành công'})
        
        except Exception as e:
            return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
    
    return render_template('forum_create_post.html', username=session.get('username'))


@app.route('/forum/edit/<post_id>', methods=['GET', 'POST'])
@login_required
def forum_edit_post(post_id):
    post = db.get_forum_post_by_id(post_id)
    
    if not post:
        flash('Bài viết không tồn tại', 'danger')
        return redirect(url_for('forum'))
    
    if post['author_id'] != session['user_id']:
        flash('Bạn không có quyền chỉnh sửa bài viết này', 'danger')
        return redirect(url_for('forum'))
    
    if request.method == 'POST':
        try:
            title = request.form.get('title', '').strip()
            content = request.form.get('content', '').strip()
            tags_str = request.form.get('tags', '').strip()
            
            if not title or not content:
                return jsonify({'success': False, 'message': 'Vui lòng nhập đầy đủ tiêu đề và nội dung'})
            
            tags = [tag.strip() for tag in tags_str.split(',') if tag.strip()] if tags_str else []
            
            attachments = post.get('attachments', [])
            
            if 'files' in request.files:
                files = request.files.getlist('files')
                for file in files:
                    if file and file.filename and allowed_file(file.filename):
                        filename = secure_filename(file.filename)
                        unique_filename = f"{uuid.uuid4().hex[:8]}_{filename}"
                        
                        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
                        file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
                        file.save(file_path)
                        
                        file_size = os.path.getsize(file_path)
                        file_ext = filename.rsplit('.', 1)[1].lower()
                        file_type = 'image' if file_ext in {'png', 'jpg', 'jpeg', 'gif'} else 'file'
                        
                        attachments.append({
                            'type': file_type,
                            'filename': filename,
                            'path': file_path.replace('\\', '/'),
                            'size': file_size
                        })
            
            post_data = {
                'title': title,
                'content': content,
                'attachments': attachments,
                'tags': tags
            }
            
            success = db.update_forum_post(post_id, post_data)
            
            if success:
                return jsonify({'success': True, 'message': 'Cập nhật bài viết thành công'})
            else:
                return jsonify({'success': False, 'message': 'Cập nhật thất bại'})
        
        except Exception as e:
            return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
    
    return render_template('forum_create_post.html', 
                         post=post, 
                         edit_mode=True,
                         username=session.get('username'))


@app.route('/forum/delete/<post_id>', methods=['POST'])
@login_required
def forum_delete_post(post_id):
    post = db.get_forum_post_by_id(post_id)
    
    if not post:
        return jsonify({'success': False, 'message': 'Bài viết không tồn tại'})
    
    if post['author_id'] != session['user_id']:
        return jsonify({'success': False, 'message': 'Bạn không có quyền xóa bài viết này'})
    
    for attachment in post.get('attachments', []):
        try:
            if os.path.exists(attachment['path']):
                os.remove(attachment['path'])
        except:
            pass
    
    db.delete_forum_post(post_id)
    
    return jsonify({'success': True, 'message': 'Xóa bài viết thành công'})


@app.route('/forum/comment/<post_id>', methods=['POST'])
@login_required
def forum_add_comment(post_id):
    try:
        post = db.get_forum_post_by_id(post_id)
        
        if not post:
            return jsonify({'success': False, 'message': 'Bài viết không tồn tại'})
        
        content = request.form.get('content', '').strip()
        
        if not content:
            return jsonify({'success': False, 'message': 'Vui lòng nhập nội dung bình luận'})
        
        attachments = []
        if 'files' in request.files:
            files = request.files.getlist('files')
            for file in files:
                if file and file.filename and allowed_file(file.filename):
                    filename = secure_filename(file.filename)
                    unique_filename = f"{uuid.uuid4().hex[:8]}_{filename}"
                    
                    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
                    file_path = os.path.join(UPLOAD_FOLDER, unique_filename)
                    file.save(file_path)
                    
                    file_size = os.path.getsize(file_path)
                    file_ext = filename.rsplit('.', 1)[1].lower()
                    file_type = 'image' if file_ext in {'png', 'jpg', 'jpeg', 'gif'} else 'file'
                    
                    attachments.append({
                        'type': file_type,
                        'filename': filename,
                        'path': file_path.replace('\\', '/'),
                        'size': file_size
                    })
        
        user = get_user_by_id(session['user_id'])
        
        comment_data = {
            'post_id': post_id,
            'author_id': session['user_id'],
            'author_name': session.get('username', 'Unknown'),
            'author_role': user.get('role', 'student') if user else 'student',
            'content': content,
            'attachments': attachments
        }
        
        comment_id = db.add_comment(comment_data)
        
        return jsonify({'success': True, 'comment_id': comment_id, 'message': 'Thêm bình luận thành công'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})


@app.route('/forum/delete-comment/<comment_id>', methods=['POST'])
@login_required
def forum_delete_comment(comment_id):
    comments = db._load_json(db.forum_comments_file)
    comment = next((c for c in comments if c['id'] == comment_id), None)
    
    if not comment:
        return jsonify({'success': False, 'message': 'Bình luận không tồn tại'})
    
    if comment['author_id'] != session['user_id']:
        return jsonify({'success': False, 'message': 'Bạn không có quyền xóa bình luận này'})
    
    for attachment in comment.get('attachments', []):
        try:
            if os.path.exists(attachment['path']):
                os.remove(attachment['path'])
        except:
            pass
    
    db.delete_comment(comment_id)
    
    return jsonify({'success': True, 'message': 'Xóa bình luận thành công'})


def format_datetime(iso_string):
    try:
        dt = datetime.fromisoformat(iso_string)
        return dt.strftime('%d/%m/%Y %H:%M')
    except:
        return iso_string
#######
@app.route('/chat')
@login_required
def chat_room():
    messages = db.get_all_chat_messages()
    
    for msg in messages:
        msg['created_at_formatted'] = format_datetime(msg['created_at'])
    
    return render_template('chat_room.html',
                         messages=messages,
                         username=session.get('username'))


@app.route('/api/chat/send', methods=['POST'])
@login_required
def send_chat_message():
    try:
        data = request.get_json()
        content = data.get('content', '').strip()
        reply_to = data.get('reply_to')
        
        if not content:
            return jsonify({'success': False, 'message': 'Nội dung không được để trống'})
        
        user = get_user_by_id(session['user_id'])
        
        message_data = {
            'content': content,
            'author_id': session['user_id'],
            'author_name': session.get('username', 'Unknown'),
            'author_role': user.get('role', 'student') if user else 'student',
            'reply_to': reply_to
        }
        
        message_id = db.add_chat_message(message_data)
        message = db.get_chat_message_by_id(message_id)
        message['created_at_formatted'] = format_datetime(message['created_at'])
        
        return jsonify({
            'success': True,
            'message': message
        })
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})


@app.route('/api/chat/messages')
@login_required
def get_chat_messages():
    try:
        last_id = request.args.get('last_id', '')
        messages = db.get_chat_messages_after(last_id)
        
        for msg in messages:
            msg['created_at_formatted'] = format_datetime(msg['created_at'])
        
        return jsonify({
            'success': True,
            'messages': messages
        })
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})


@app.route('/api/chat/delete/<message_id>', methods=['POST'])
@login_required
def delete_chat_message(message_id):
    try:
        message = db.get_chat_message_by_id(message_id)
        
        if not message:
            return jsonify({'success': False, 'message': 'Tin nhắn không tồn tại'})
        
        if message['author_id'] != session['user_id']:
            return jsonify({'success': False, 'message': 'Bạn không có quyền xóa tin nhắn này'})
        
        db.delete_chat_message(message_id)
        
        return jsonify({'success': True, 'message': 'Đã xóa tin nhắn'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'Lỗi: {str(e)}'})
################
#game

@app.route("/enter_nickname")
def enter_nickname():
    return render_template("nickname.html")

@app.route("/start_game", methods=["POST"])
def start_game():
    nickname = request.form["nickname"]
    bai = request.form["bai"]
    session["nickname"] = nickname
    session["bai"] = bai
    return redirect("/game")

@app.route("/game")
def game():
    if "nickname" not in session or "bai" not in session:
        return redirect("/enter_nickname")
    return render_template("game.html")

@app.route("/get_questions")
def get_questions():
    bai = session.get("bai", "bai_1")
    with open("questions.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    questions = data.get(bai, [])
    random.shuffle(questions)
    for q in questions:
        random.shuffle(q["options"])
    return jsonify(questions[:20])

@app.route("/submit_score", methods=["POST"])
def submit_score():
    nickname = session.get("nickname")
    bai = session.get("bai")
    score = request.json["score"]

    if not nickname:
        return jsonify({"status": "error", "message": "No nickname found"})
    if not bai:
        return jsonify({"status": "error", "message": "No bai found"})

    if not os.path.exists("scores.json"):
        with open("scores.json", "w", encoding="utf-8") as f:
            json.dump([], f)

    with open("scores.json", "r+", encoding="utf-8") as f:
        scores = json.load(f)
        now = datetime.now().strftime("%d/%m/%Y %H:%M")

        existing = next((s for s in scores if s["nickname"] == nickname and s.get("bai") == bai), None)

        if existing:
            if score > existing["score"]:
                existing["score"] = score
                existing["time"] = now
        else:
            scores.append({
                "nickname": nickname,
                "score": score,
                "time": now,
                "bai": bai
            })

        filtered = [s for s in scores if s.get("bai") == bai]
        top50 = sorted(filtered, key=lambda x: x["score"], reverse=True)[:50]

        others = [s for s in scores if s.get("bai") != bai]
        final_scores = others + top50

        f.seek(0)
        json.dump(final_scores, f, ensure_ascii=False, indent=2)
        f.truncate()

    return jsonify({"status": "ok"})

@app.route("/leaderboard")
def leaderboard():
    bai = session.get("bai")

    if not bai:
        bai = "bai_1"

    if not os.path.exists("scores.json"):
        top5 = []
    else:
        with open("scores.json", "r", encoding="utf-8") as f:
            scores = json.load(f)

        filtered = [s for s in scores if s.get("bai") == bai]
        top5 = sorted(filtered, key=lambda x: x["score"], reverse=True)[:5]

    return render_template("leaderboard.html", players=top5, bai=bai)

# Nếu cần giữ cả hai, đổi tên route
@app.route('/chatbot')
@login_required
def chatbot():
    """
    Hien thi trang chatbot
    """
    return render_template('chatbot.html', 
                         username=session.get('username'),
                         user_role=session.get('role'))


@app.route('/api/chat', methods=['POST'])
@login_required
def chat():
    """
    API chat chinh - xu ly ca text va ve hinh
    """
    try:
        data = request.get_json()
        user_message = data.get('message', '').strip()
        
        if not user_message:
            return jsonify({
                'success': False,
                'error': 'Tin nhan trong'
            }), 400
        
        # Goi Gemini
        response = chat_with_gemini(user_message)
        
        # Xu ly response de tach text va diagrams
        processed = process_response(response)
        
        # Luu vao database
        db.add_chat_message({
            'content': user_message,
            'author_id': session['user_id'],
            'author_name': session['username'],
            'author_role': session.get('role', 'student'),
            'response': response,
            'has_diagrams': processed['has_diagrams']
        })
        
        return jsonify({
            'success': True,
            'response': response,
            'processed': processed
        })
        
    except Exception as e:
        print(f"Loi chat API: {str(e)}")
        return jsonify({
            'success': False,
            'error': 'Co loi xay ra khi xu ly tin nhan',
            'details': str(e)
        }), 500


@app.route('/api/chat/history', methods=['GET'])
@login_required
def get_chat_history():
    """
    Lay lich su chat cua user
    """
    try:
        user_id = session['user_id']
        messages = db.get_all_chat_messages()
        
        # Filter tin nhan cua user
        user_messages = [
            m for m in messages 
            if m.get('author_id') == user_id
        ]
        
        return jsonify({
            'success': True,
            'messages': user_messages[-50:]
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/chat/clear', methods=['POST'])
@login_required
def clear_chat():
    """
    Xoa lich su chat
    """
    try:
        # Logic xoa chat o day
        return jsonify({
            'success': True,
            'message': 'Da xoa lich su chat'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

###############
@app.route("/logout_old")  # Đổi URL
def logout_old():
    session.clear()
    return redirect("/login")
##############
if __name__ == '__main__':
    os.makedirs('data', exist_ok=True)
    os.makedirs('static/css', exist_ok=True)
    os.makedirs('static/js', exist_ok=True)
    os.makedirs('templates', exist_ok=True)
    
    app.run(debug=True, host='0.0.0.0', port=5000)