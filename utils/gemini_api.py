import os
import json
import mammoth
import google.generativeai as genai
from datetime import datetime
from dotenv import load_dotenv
from werkzeug.utils import secure_filename

load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    raise ValueError("Khong tim thay GEMINI_API_KEY trong file .env")

genai.configure(api_key=GEMINI_API_KEY)

UPLOAD_FOLDER = 'uploads/exams'
ALLOWED_EXTENSIONS = {'docx', 'doc'}
MODEL_NAME = 'gemini-2.5-flash'

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

SUBJECTS_CONFIG = {
    'toan': {
        'name': 'Toan',
        'has_formulas': True,
        'default_time': 45
    },
    'vat_ly': {
        'name': 'Vat Ly',
        'has_formulas': True,
        'default_time': 45
    },
    'hoa_hoc': {
        'name': 'Hoa Hoc',
        'has_formulas': True,
        'default_time': 45
    },
    'sinh_hoc': {
        'name': 'Sinh Hoc',
        'has_formulas': False,
        'default_time': 45
    },
    'ngu_van': {
        'name': 'Ngu Van',
        'has_formulas': False,
        'default_time': 60
    },
    'tieng_anh': {
        'name': 'Tieng Anh',
        'has_formulas': False,
        'default_time': 45
    },
    'lich_su': {
        'name': 'Lich Su',
        'has_formulas': False,
        'default_time': 45
    },
    'dia_ly': {
        'name': 'Dia Ly',
        'has_formulas': False,
        'default_time': 45
    }
}


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_text_from_docx(file_path):
    try:
        with open(file_path, 'rb') as docx_file:
            result = mammoth.extract_raw_text(docx_file)
            return result.value
    except Exception as e:
        print(f"Loi doc file Word: {str(e)}")
        return None


def convert_to_latex_quiz(text_content, subject, time_limit):
    subject_info = SUBJECTS_CONFIG.get(subject, SUBJECTS_CONFIG['toan'])
    has_formulas = subject_info['has_formulas']
    
    system_prompt = f"""
Ban la chuyen gia bien soan de thi trac nghiem cho mon {subject_info['name']} cap THCS.

NHIEM VU: Chuyen doi noi dung thanh de thi trac nghiem JSON chuan.

QUY TAC LATEX (RAT QUAN TRONG):
1. MOI cong thuc toan/ly/hoa phai dung cu phap LaTeX chuan
2. Inline math: $x^2 + 3x - 5 = 0$
3. Display math: $$\\frac{{a + b}}{{c}}$$
4. Phan so: \\frac{{tu}}{{mau}}
5. Luy thua: x^{{2}}, a^{{n}}
6. Can bac hai: \\sqrt{{x}}
7. He phuong trinh:
   $$\\begin{{cases}}
   2x + y = 7 \\\\
   x - y = 2
   \\end{{cases}}$$
8. KHONG dung markdown **, __, # trong van ban
9. KHONG dung icon, emoji

YEU CAU:
- Tao 10-20 cau hoi trac nghiem
- Moi cau co 4 dap an (A, B, C, D)
- Chi 1 dap an dung
- Co giai thich chi tiet cho dap an dung
- Voi mon co cong thuc: BAT BUOC dung LaTeX cho moi bieu thuc toan hoc

TRA VE DUNG DINH DANG JSON (KHONG them ```json):
{{
  "exam_title": "Ten de thi",
  "subject": "{subject}",
  "time_limit": {time_limit},
  "total_questions": 15,
  "questions": [
    {{
      "id": "q1",
      "number": 1,
      "question": "Cau hoi (dung LaTeX neu co cong thuc)",
      "options": [
        "A. Dap an A (dung LaTeX neu co)",
        "B. Dap an B",
        "C. Dap an C",
        "D. Dap an D"
      ],
      "correct_answer": "A",
      "explanation": "Giai thich chi tiet (dung LaTeX neu co)",
      "difficulty": "easy|medium|hard"
    }}
  ]
}}
"""
    
    try:
        model = genai.GenerativeModel(
            MODEL_NAME,
            system_instruction=system_prompt
        )
        
        prompt = f"""
NOI DUNG TAI LIEU:
{text_content[:8000]}

Hay tao de thi trac nghiem cho mon {subject_info['name']}.
{'Chu y: Mon nay co nhieu cong thuc, phai dung LaTeX chuan.' if has_formulas else ''}
Thoi gian lam bai: {time_limit} phut.
"""
        
        response = model.generate_content(prompt)
        result_text = response.text.strip()
        
        if '```json' in result_text:
            result_text = result_text.split('```json')[1].split('```')[0].strip()
        elif '```' in result_text:
            result_text = result_text.split('```')[1].split('```')[0].strip()
        
        exam_data = json.loads(result_text)
        
        exam_data['subject'] = subject
        exam_data['subject_name'] = subject_info['name']
        exam_data['created_at'] = datetime.now().isoformat()
        
        return {
            'success': True,
            'exam_data': exam_data
        }
    
    except json.JSONDecodeError as e:
        print(f"Loi parse JSON: {e}")
        return {
            'success': False,
            'error': 'AI tra ve dinh dang khong hop le'
        }
    except Exception as e:
        print(f"Loi AI: {e}")
        return {
            'success': False,
            'error': str(e)
        }


def save_exam_to_database(exam_data, teacher_id):
    exams_file = 'data/teacher_exams.json'
    
    os.makedirs('data', exist_ok=True)
    
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            all_exams = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        all_exams = []
    
    exam_id = f"exam_{datetime.now().strftime('%Y%m%d%H%M%S')}_{len(all_exams) + 1}"
    
    exam_record = {
        'id': exam_id,
        'teacher_id': teacher_id,
        'title': exam_data.get('exam_title', 'De thi'),
        'subject': exam_data.get('subject'),
        'subject_name': exam_data.get('subject_name'),
        'time_limit': exam_data.get('time_limit', 45),
        'total_questions': exam_data.get('total_questions', 0),
        'questions': exam_data.get('questions', []),
        'created_at': exam_data.get('created_at'),
        'status': 'active',
        'submissions_count': 0
    }
    
    all_exams.append(exam_record)
    
    with open(exams_file, 'w', encoding='utf-8') as f:
        json.dump(all_exams, f, ensure_ascii=False, indent=2)
    
    return exam_id


def get_exams_by_teacher(teacher_id):
    exams_file = 'data/teacher_exams.json'
    
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            all_exams = json.load(f)
        
        teacher_exams = [e for e in all_exams if e['teacher_id'] == teacher_id]
        teacher_exams.sort(key=lambda x: x.get('created_at', ''), reverse=True)
        
        return teacher_exams
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def get_exam_by_id(exam_id):
    exams_file = 'data/teacher_exams.json'
    
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            all_exams = json.load(f)
        
        return next((e for e in all_exams if e['id'] == exam_id), None)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def delete_exam(exam_id, teacher_id):
    exams_file = 'data/teacher_exams.json'
    
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            all_exams = json.load(f)
        
        exam = next((e for e in all_exams if e['id'] == exam_id), None)
        
        if not exam:
            return {'success': False, 'message': 'De thi khong ton tai'}
        
        if exam['teacher_id'] != teacher_id:
            return {'success': False, 'message': 'Ban khong co quyen xoa de thi nay'}
        
        all_exams = [e for e in all_exams if e['id'] != exam_id]
        
        with open(exams_file, 'w', encoding='utf-8') as f:
            json.dump(all_exams, f, ensure_ascii=False, indent=2)
        
        return {'success': True, 'message': 'Xoa de thi thanh cong'}
    
    except Exception as e:
        return {'success': False, 'message': str(e)}


def submit_student_answer(exam_id, student_id, answers):
    exam = get_exam_by_id(exam_id)
    
    if not exam:
        return {'success': False, 'message': 'De thi khong ton tai'}
    
    questions = exam.get('questions', [])
    correct_count = 0
    wrong_answers = []
    
    for q in questions:
        q_id = q['id']
        user_answer = answers.get(q_id, '').strip().upper()
        correct_answer = q['correct_answer'].strip().upper()
        
        if user_answer == correct_answer:
            correct_count += 1
        else:
            wrong_answers.append({
                'question_number': q['number'],
                'question': q['question'],
                'user_answer': user_answer if user_answer else 'Khong tra loi',
                'correct_answer': correct_answer,
                'explanation': q.get('explanation', '')
            })
    
    total_questions = len(questions)
    score = round((correct_count / total_questions) * 10, 2) if total_questions > 0 else 0
    
    submissions_file = 'data/exam_submissions.json'
    
    try:
        with open(submissions_file, 'r', encoding='utf-8') as f:
            all_submissions = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        all_submissions = []
    
    submission = {
        'id': f"sub_{datetime.now().strftime('%Y%m%d%H%M%S')}_{len(all_submissions) + 1}",
        'exam_id': exam_id,
        'student_id': student_id,
        'exam_title': exam.get('title'),
        'subject': exam.get('subject'),
        'subject_name': exam.get('subject_name'),
        'score': score,
        'correct_count': correct_count,
        'total_questions': total_questions,
        'percentage': round((correct_count / total_questions) * 100, 1),
        'wrong_answers': wrong_answers,
        'submitted_at': datetime.now().isoformat()
    }
    
    all_submissions.append(submission)
    
    with open(submissions_file, 'w', encoding='utf-8') as f:
        json.dump(all_submissions, f, ensure_ascii=False, indent=2)
    
    exams_file = 'data/teacher_exams.json'
    try:
        with open(exams_file, 'r', encoding='utf-8') as f:
            all_exams = json.load(f)
        
        for i, e in enumerate(all_exams):
            if e['id'] == exam_id:
                all_exams[i]['submissions_count'] = all_exams[i].get('submissions_count', 0) + 1
                break
        
        with open(exams_file, 'w', encoding='utf-8') as f:
            json.dump(all_exams, f, ensure_ascii=False, indent=2)
    except:
        pass
    
    return {
        'success': True,
        'submission': submission
    }


def get_exam_submissions(exam_id, teacher_id):
    exam = get_exam_by_id(exam_id)
    
    if not exam:
        return {'success': False, 'message': 'De thi khong ton tai'}
    
    if exam['teacher_id'] != teacher_id:
        return {'success': False, 'message': 'Ban khong co quyen xem bai nop'}
    
    submissions_file = 'data/exam_submissions.json'
    
    try:
        with open(submissions_file, 'r', encoding='utf-8') as f:
            all_submissions = json.load(f)
        
        exam_submissions = [s for s in all_submissions if s['exam_id'] == exam_id]
        exam_submissions.sort(key=lambda x: x.get('submitted_at', ''), reverse=True)
        
        return {
            'success': True,
            'submissions': exam_submissions,
            'exam': exam
        }
    except (FileNotFoundError, json.JSONDecodeError):
        return {
            'success': True,
            'submissions': [],
            'exam': exam
        }


def get_student_submissions(student_id):
    submissions_file = 'data/exam_submissions.json'
    
    try:
        with open(submissions_file, 'r', encoding='utf-8') as f:
            all_submissions = json.load(f)
        
        student_submissions = [s for s in all_submissions if s['student_id'] == student_id]
        student_submissions.sort(key=lambda x: x.get('submitted_at', ''), reverse=True)
        
        return student_submissions
    except (FileNotFoundError, json.JSONDecodeError):
        return []
#########
def grade_essay_with_ai(essay_content, question, subject):
    """
    Chấm bài tự luận bằng AI Gemini
    Trả về điểm chi tiết theo từng tiêu chí
    """
    try:
        model = genai.GenerativeModel(MODEL_NAME)
        
        # Lấy rubric từ câu hỏi
        rubric = question.get('grading_rubric', {})
        max_score = question.get('points', 10)
        
        # Tạo prompt chi tiết
        rubric_text = "\n".join([
            f"- {criterion}: {config.get('description', '')} ({config.get('weight_percent', 0)}%)"
            for criterion, config in rubric.items()
        ])
        
        prompt = f"""
Bạn là giáo viên chấm bài tự luận môn {SUBJECTS_CONFIG.get(subject, {}).get('name', subject)}.

CÂU HỎI:
{question.get('question', '')}

BÀI LÀM CỦA HỌC SINH:
{essay_content}

TIÊU CHÍ CHẤM ĐIỂM (thang điểm 10 cho mỗi tiêu chí):
{rubric_text}

YÊU CẦU:
1. Đánh giá từng tiêu chí trên thang điểm 0-10
2. Đưa ra nhận xét chi tiết cho mỗi tiêu chí
3. Tổng hợp nhận xét chung

TRẢ VỀ JSON (KHÔNG thêm ```json hoặc markdown):
{{
  "content_quality": {{
    "score": 8.0,
    "feedback": "Nội dung chính xác, đầy đủ..."
  }},
  "organization": {{
    "score": 7.5,
    "feedback": "Bố cục rõ ràng, mạch lạc..."
  }},
  "language": {{
    "score": 8.5,
    "feedback": "Ngôn từ phong phú, chính xác..."
  }},
  "creativity": {{
    "score": 7.0,
    "feedback": "Có ý tưởng mới, sáng tạo..."
  }},
  "overall_feedback": "Tổng quan: Bài làm tốt, cần cải thiện..."
}}
"""
        
        response = model.generate_content(prompt)
        result_text = response.text.strip()
        
        # Xử lý response - loại bỏ markdown wrapper
        if '```json' in result_text:
            result_text = result_text.split('```json')[1].split('```')[0].strip()
        elif '```' in result_text:
            result_text = result_text.split('```')[1].split('```')[0].strip()
        
        # Parse JSON
        feedback = json.loads(result_text)
        
        return feedback
    
    except json.JSONDecodeError as e:
        print(f"Lỗi parse JSON từ AI: {e}")
        print(f"Response text: {result_text}")
        
        # Trả về feedback mặc định nếu lỗi
        default_feedback = {}
        for criterion in question.get('grading_rubric', {}).keys():
            default_feedback[criterion] = {
                'score': 5.0,
                'feedback': 'Lỗi hệ thống chấm bài, vui lòng thử lại'
            }
        default_feedback['overall_feedback'] = 'Lỗi hệ thống chấm bài'
        
        return default_feedback
    
    except Exception as e:
        print(f"Lỗi grade_essay_with_ai: {str(e)}")
        
        # Trả về feedback mặc định
        default_feedback = {}
        for criterion in question.get('grading_rubric', {}).keys():
            default_feedback[criterion] = {
                'score': 5.0,
                'feedback': f'Lỗi: {str(e)}'
            }
        default_feedback['overall_feedback'] = f'Lỗi hệ thống: {str(e)}'
        
        return default_feedback


def analyze_exam_results(analysis_data):
    """
    Phân tích kết quả bài thi bằng AI
    Đưa ra nhận xét và gợi ý học tập
    """
    try:
        model = genai.GenerativeModel(MODEL_NAME)
        
        subject_name = analysis_data.get('subject_name', '')
        exam_title = analysis_data.get('exam_title', '')
        total_score = analysis_data.get('total_score', 0)
        correct_count = analysis_data.get('correct_count', 0)
        total_questions = analysis_data.get('total_questions', 0)
        wrong_answers = analysis_data.get('wrong_answers', [])
        
        # Tạo danh sách câu sai
        wrong_list = "\n".join([
            f"Câu {w['question_number']}: {w['question_text']}\n"
            f"  - Bạn chọn: {w['user_answer']}\n"
            f"  - Đáp án đúng: {w['correct_answer']}\n"
            f"  - Giải thích: {w['explanation']}"
            for w in wrong_answers[:5]  # Chỉ phân tích 5 câu đầu
        ])
        
        prompt = f"""
Bạn là giáo viên môn {subject_name}. Hãy phân tích kết quả bài thi của học sinh.

THÔNG TIN BÀI THI:
- Đề thi: {exam_title}
- Điểm số: {total_score}/10
- Số câu đúng: {correct_count}/{total_questions}
- Tỷ lệ đúng: {round(correct_count/total_questions*100, 1) if total_questions > 0 else 0}%

CÁC CÂU TRẢ LỜI SAI:
{wrong_list}

YÊU CẦU PHÂN TÍCH:
1. Đánh giá tổng quan về kết quả (2-3 câu)
2. Phân tích điểm mạnh của học sinh
3. Phân tích điểm yếu và nguyên nhân có thể
4. Đưa ra 3-5 gợi ý cụ thể để cải thiện
5. Khuyến khích động viên học sinh

TRẢ VỀ JSON (KHÔNG thêm ```json):
{{
  "overall_assessment": "Đánh giá tổng quan...",
  "strengths": ["Điểm mạnh 1", "Điểm mạnh 2"],
  "weaknesses": ["Điểm yếu 1", "Điểm yếu 2"],
  "suggestions": ["Gợi ý 1", "Gợi ý 2", "Gợi ý 3"],
  "encouragement": "Lời động viên..."
}}
"""
        
        response = model.generate_content(prompt)
        result_text = response.text.strip()
        
        # Xử lý response
        if '```json' in result_text:
            result_text = result_text.split('```json')[1].split('```')[0].strip()
        elif '```' in result_text:
            result_text = result_text.split('```')[1].split('```')[0].strip()
        
        analysis = json.loads(result_text)
        
        return analysis
    
    except Exception as e:
        print(f"Lỗi analyze_exam_results: {str(e)}")
        return None
####
def chat_with_gemini(message, conversation_history=None):
    """
    Chat với Gemini AI
    """
    try:
        model = genai.GenerativeModel(MODEL_NAME)
        
        # Xây dựng context từ lịch sử hội thoại
        if conversation_history:
            full_prompt = "\n".join([
                f"{'User' if msg['role'] == 'user' else 'Assistant'}: {msg['content']}"
                for msg in conversation_history
            ])
            full_prompt += f"\nUser: {message}"
        else:
            full_prompt = message
        
        response = model.generate_content(full_prompt)
        return response.text
    
    except Exception as e:
        print(f"Lỗi khi chat với Gemini: {str(e)}")
        return f"Xin lỗi, đã có lỗi xảy ra: {str(e)}"


def process_response(response):
    """
    Xử lý response từ Gemini
    """
    return response
####
if __name__ == "__main__":
    print("Backend chuc nang tao de thi tu Word")
    print("Cac mon ho tro:", list(SUBJECTS_CONFIG.keys()))