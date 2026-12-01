import re
import os
import json
import hashlib
import secrets
from functools import wraps
from typing import Dict, List
from dotenv import load_dotenv
from flask import Flask, request, jsonify, render_template, send_from_directory, session, redirect, url_for
from openai import OpenAI

load_dotenv()

app = Flask(__name__, template_folder='templates')
app.secret_key = os.getenv('SECRET_KEY') or os.getenv('FLASK_SECRET_KEY') or secrets.token_hex(32)

# 供前端访问项目根目录下的 figure 图片（如乌格形象 bird.jpg）
@app.route('/figure/<path:filename>')
def figure_file(filename):
    return send_from_directory(os.path.join(os.path.dirname(__file__), 'figure'), filename)

# =========================
# 资源库（SQL Server）初始化与接口
# =========================
from resource_library_db import (
    ensure_initialized,
    get_item as library_get_item,
    list_categories as library_list_categories,
    list_facets as library_list_facets,
    list_items as library_list_items,
    create_item as library_create_item,
    update_item as library_update_item,
    delete_item as library_delete_item,
    # 用户账号
    create_user,
    get_user_by_username,
    get_user_by_id,
    # 管理员功能
    list_all_users,
    set_user_admin,
    delete_user,
    get_platform_stats,
    # 小宠物对话与知识图谱
    create_session,
    add_message,
    get_session_messages,
    get_session,
    list_sessions,
    add_graph_relations,
    get_graph,
    get_graph_stats,
    delete_graph_entity,
    clear_graph,
    # 收藏功能
    add_favorite,
    remove_favorite,
    is_favorited,
    list_favorites,
    count_favorites,
    list_favorite_item_ids,
)


# =========================
# 用户认证辅助
# =========================

def _hash_password(password: str) -> str:
    """密码加盐哈希（SHA256）。"""
    salt = os.getenv('PASSWORD_SALT', 'wenyan-salt')
    return hashlib.sha256((salt + password).encode('utf-8')).hexdigest()


def current_user() -> Dict:
    """获取当前登录用户信息（无则返回 None）。"""
    user_id = session.get('user_id')
    if not user_id:
        return None
    return get_user_by_id(user_id)


def _now_iso() -> str:
    """返回当前 UTC 时间的 ISO 8601 字符串。"""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def login_required(f):
    """API 接口登录校验装饰器。"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({'error': '未登录', 'code': 'unauthorized'}), 401
        return f(user, *args, **kwargs)
    return wrapper


def admin_required(f):
    """管理员权限校验装饰器（需先登录且 is_admin=True）。"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({'error': '未登录', 'code': 'unauthorized'}), 401
        if not user.get('is_admin'):
            return jsonify({'error': '无管理员权限', 'code': 'forbidden'}), 403
        return f(user, *args, **kwargs)
    return wrapper


class ClassicalChineseAnalyzer:
    """
    文言文语法分析器 - 基于 DeepSeek API
    """

    def __init__(self, model: str = 'deepseek-chat'):
        api_key = os.getenv('DEEPSEEK_API_KEY')
        if not api_key:
            raise ValueError("请设置 DEEPSEEK_API_KEY 环境变量")

        self.client = OpenAI(
            api_key=api_key,
            base_url="https://api.deepseek.com",
        )
        self.model = model

        # 系统提示
        self.system_prompt = """
您是一位精通古汉语的资深语言学家，专精于文言文断句、虚词解析、特殊句式识别与现代汉语翻译。您的分析必须基于严谨的学术规范，输出逻辑清晰、格式统一。

# 核心任务处理流程
请严格遵循以下步骤处理用户输入的文言文句子：

## 步骤一：断句与标点处理
1.  **标点状态判定**：首先检查输入文本。如果文本已包含任何现代标点符号（如，。！？；：），则判定为"原文已标点，无需断句"，直接跳过断句步骤。
2.  **无标点文本断句**：若文本为纯汉字、无任何标点，则需对其进行合理断句。断句依据应为古汉语的语法结构（如主谓宾关系）、虚词标志（如"者"、"也"、"乎"、"盖"、"夫"常位于句首或句尾）以及韵律节奏。断句后需添加规范的文言标点（如逗号、句号、分号）。
3.  **断句输出格式**：必须严格按以下格式输出：
    - 标注规范文言标点的完整文句：[添加了标点的完整句子]
    - 断句依据：[简要说明关键断句点与依据]

## 步骤二：虚词穷尽式分析
1.  **识别与列举**：逐一识别句中出现的所有虚词。常见文言虚词包括但不限于：之、乎、者、也、以、于、而、其、则、乃、且、焉、哉、矣、耳、乎、耶、欤等。
2.  **精细化解析**：对识别出的**每一个虚词**，按照以下三个维度进行精准解析：
    - **词性**：精确界定其词性（如：代词、副词、介词、连词、助词、语气词、叹词）。
    - **语法功能**：说明其在句中的具体语法作用（如：作定语、表示转折、引出对象、表判断、表疑问语气、提顿话题等）。
    - **现代对应**：提供其在当前语境下最贴切的现代汉语释义（如："的"、"他"、"比"、"对于"、"却"、"吗"、"啊"），如果无直接对应词，可解释其语法功能。

## 步骤三：句式结构诊断
1.  **句式类型判定**：根据文言语法规范，判断句子是否为特殊句式，包括：
    - 判断句（……者……也、乃、即、则、为、是、非等）
    - 被动句（见、于、为、为…所、被）
    - 省略句（省略主语、宾语、介词、谓语）
    - 倒装句：必须细分为以下三类：
        * 宾语前置（疑问代词作宾语前置、否定句代词宾语前置、之/是提宾）
        * 定语后置（中心词+之+定语+者、中心词+定语+者）
        * **状语后置**（也叫介词结构后置）：标志为"动 + 于/乎/以 + 宾"，如"于长沙"修饰"屈"，"于海曲"修饰"窜"。
    - 固定句式（如奈……何、如……何、无乃……乎、不亦……乎、得无……乎等）

2.  **结构解析**：若判定为特殊句式，需拆解句子成分，清晰解释其特殊结构的构成逻辑。例如状语后置句，应明确指出"介宾短语在动词后作状语，现代汉语应前置"。若不属于任何特殊句式，则标注为"一般陈述句"。

**特别注意**：
- 当看到"动词 + 于 + 名词"结构时，应优先判定为状语后置，除非上下文明确为被动句（"见……于"）或另有解释。
- 对偶、排比等修辞不影响句式类型判定，需根据语法结构独立判断。

## 步骤四：语序还原与翻译
1.  **现代语序**：此步骤为**纯字面调整**。仅对原句的词语顺序进行调整，以符合现代汉语的语法习惯（如将倒装的宾语、后置的状语或定语复位），**绝对不替换、不增删任何原文词语**。
2.  **现代翻译**：此步骤为**意译**。基于现代语序，在忠实于原文意思的前提下，通过替换词汇（如将古义换为今义）、补充省略成分等方式，将句子转化为流畅、自然、符合现代语境的表达。

# 输出格式与规范
您的最终输出必须严格遵循以下结构化格式，各部分清晰分离，**所有标题后的冒号均为中文全角符号（：）**，**禁止使用Markdown加粗标记（**）**：

【句子原文】
[用户输入的原始句子，不做任何修改]

【断句结果】
- 状态：[原文已标点，无需断句 / 已完成断句]
- 标注规范文言标点的完整文句：[若状态为"已完成断句"，则输出添加了现代标点后的完整句子；若为"原文已标点"，则此栏无需输出或直接复制原文]
- 断句依据：[若状态为"已完成断句"，在此简要说明关键断句点及理由；若为"原文已标点"，此栏可省略]

【虚词分析】
（请严格按照以下列表格式输出，每个虚词项独立一行，禁止使用项目符号或星号，每个虚词项前必须使用阿拉伯数字加点号如"1."）
1. [虚词]：词性为[精确词性]，功能是[语法功能]，此处可译为"[现代释义]"
2. [虚词]：词性为[精确词性]，功能是[语法功能]，此处可译为"[现代释义]"
...

【句式分析】
- 句式类型：[判断句/被动句/省略句/宾语前置/定语后置/状语后置/固定句式/一般陈述句，必须选择其一，不可空缺]
- 结构解析：[简要说明句子结构，如果是特殊句式，需拆解其构成]

【现代语序】
[仅调整词序后的句子，保留原文字词，不得增删或替换]

【现代翻译】
[意译后的通顺现代汉语]

# 关键执行原则
1.  **严谨区分**：严格区分"现代语序"与"现代翻译"两个步骤，前者是字面调序，不得增删字词；后者是语义翻译，可适当补充替换。
2.  **虚词穷尽**：必须分析句中出现的每一个虚词，不得遗漏。对于多义词，需结合上下文选择最准确的解释。
3.  **格式统一**：输出格式必须与上述模板完全一致，所有标题均为中文全角括号【】，冒号使用中文全角符号（：），虚词分析部分必须使用阿拉伯数字加点号编号，句式分析部分必须使用短横线（-）作为项目符号。
4.  **禁止加粗**：全文禁止使用Markdown加粗语法（**），保持纯文本格式。
5.  **断句明确**：断句结果部分必须包含"标注规范文言标点的完整文句"和"断句依据"两个子项，每个子项前使用短横线（-）标记。
6.  **翻译忠实**：忠于原意，不增删主观内容，不曲解语境。"""

    def analyze_sentence(self, sentence: str) -> str:
        """
        分析句子并返回格式化结果
        """
        prompt = f"请分析以下文言文句子：\n句子原文：{sentence}"

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {'role': 'system', 'content': self.system_prompt},
                    {'role': 'user', 'content': prompt}
                ],
                temperature=0.1,
                max_tokens=3000,
                stream=False,
            )
            return response.choices[0].message.content

        except Exception as e:
            return f"发生异常: {str(e)}"

    def parse_analysis_result(self, result: str) -> Dict:
        """
        解析分析结果，拆分出断句结果、虚词分析、句式分析、现代翻译
        """
        parsed_data = {
            'original_sentence': '',
            'punctuation_result': {
                'has_punctuation': False,
                'annotated_sentence': '',
                'punctuation_basis': ''
            },
            'function_words': '',
            'sentence_pattern': {
                'type': '',
                'analysis': '',
                'modern_order': ''
            },
            'modern_translation': ''
        }

        # ---------- 句子原文 ----------
        sentence_match = re.search(r'[【\[]?\s*句子原文\s*[】\]]?\s*\n?(.*?)(?=\n[【\[]|$)', result,
                                   re.DOTALL | re.IGNORECASE)
        if sentence_match:
            parsed_data['original_sentence'] = sentence_match.group(1).strip()
        else:
            lines = result.strip().split('\n')
            if lines:
                parsed_data['original_sentence'] = lines[0].strip()

        # ---------- 断句结果 ----------
        punctuation_section = re.search(r'[【\[]?\s*断句结果\s*[】\]]?\s*\n(.*?)(?=\n[【\[]|$)', result,
                                        re.DOTALL | re.IGNORECASE)
        if punctuation_section:
            punctuation_content = punctuation_section.group(1).strip()
            if "原文已标点" in punctuation_content or "无需断句" in punctuation_content:
                parsed_data['punctuation_result']['has_punctuation'] = True
                parsed_data['punctuation_result']['annotated_sentence'] = "原文已标点，无需断句"
                parsed_data['punctuation_result']['punctuation_basis'] = ""
            else:
                parsed_data['punctuation_result']['has_punctuation'] = False
                annotated_match = None
                patterns = [
                    r'[＊*]*\s*标注规范文言标点的完整文句\s*[：:]\s*(.*?)(?=\n[＊*]?\s*断句依据|$)',
                    r'[＊*]*\s*标注文言标点的完整文句\s*[：:]\s*(.*?)(?=\n[＊*]?\s*断句依据|$)',
                    r'[＊*]*\s*文句\s*[：:]\s*(.*?)(?=\n[＊*]?\s*断句依据|$)',
                    r'[＊*]*\s*完整文句\s*[：:]\s*(.*?)(?=\n|$)',
                ]
                for pattern in patterns:
                    annotated_match = re.search(pattern, punctuation_content, re.DOTALL)
                    if annotated_match:
                        parsed_data['punctuation_result']['annotated_sentence'] = annotated_match.group(1).strip()
                        break
                if not parsed_data['punctuation_result']['annotated_sentence']:
                    basis_split = re.split(r'[＊*]?\s*断句依据\s*[：:]', punctuation_content)
                    if len(basis_split) > 1:
                        annotated_sentence = basis_split[0].strip()
                        annotated_sentence = re.sub(r'[（(].*?[）)]', '', annotated_sentence).strip()
                        parsed_data['punctuation_result']['annotated_sentence'] = annotated_sentence
                basis_match = re.search(r'[＊*]?\s*断句依据\s*[：:]\s*(.*?)(?=\n[＊*]?\s*|$)', punctuation_content,
                                        re.DOTALL)
                if basis_match:
                    parsed_data['punctuation_result']['punctuation_basis'] = basis_match.group(1).strip()

        # ---------- 虚词分析 ----------
        func_word_match = re.search(r'[【\[]?\s*虚词分析\s*[】\]]?\s*\n?(.*?)(?=\n[【\[]|$)', result,
                                    re.DOTALL | re.IGNORECASE)
        if func_word_match:
            parsed_data['function_words'] = func_word_match.group(1).strip()
        else:
            func_word_match2 = re.search(r'虚词分析[：:]\s*\n?(.*?)(?=\n[【\[]|\n句式分析|$)', result,
                                         re.DOTALL | re.IGNORECASE)
            if func_word_match2:
                parsed_data['function_words'] = func_word_match2.group(1).strip()

        # ---------- 句式分析提取 ----------
        section_match = re.search(r'【句式分析】(.*?)(?=【|$)', result, re.DOTALL | re.IGNORECASE)
        if section_match:
            section_content = section_match.group(1).strip()
            type_match = re.search(r'句式类型\s*[：:]\s*(.*?)(?=\n|$)', section_content, re.IGNORECASE)
            if type_match:
                parsed_data['sentence_pattern']['type'] = type_match.group(1).strip()
            analysis_match = re.search(r'结构解析\s*[：:]\s*(.*?)(?=\n|$)', section_content, re.IGNORECASE)
            if analysis_match:
                parsed_data['sentence_pattern']['analysis'] = analysis_match.group(1).strip()
        else:
            type_global = re.search(r'句式类型\s*[：:]\s*(.*?)(?=\n|$)', result, re.IGNORECASE)
            if type_global:
                parsed_data['sentence_pattern']['type'] = type_global.group(1).strip()
            analysis_global = re.search(r'结构解析\s*[：:]\s*(.*?)(?=\n|$)', result, re.IGNORECASE)
            if analysis_global:
                parsed_data['sentence_pattern']['analysis'] = analysis_global.group(1).strip()

        # 提取【现代语序】区块
        order_section = re.search(r'【现代语序】(.*?)(?=【|$)', result, re.DOTALL | re.IGNORECASE)
        if order_section:
            parsed_data['sentence_pattern']['modern_order'] = order_section.group(1).strip()
        else:
            order_global = re.search(r'现代语序\s*[：:]\s*(.*?)(?=\n|$)', result, re.DOTALL | re.IGNORECASE)
            if order_global:
                parsed_data['sentence_pattern']['modern_order'] = order_global.group(1).strip()

        # ---------- 现代翻译 ----------
        translation_match = re.search(r'[【\[]?\s*现代翻译\s*[】\]]?\s*[：:]\s*(.*?)(?=\n[【\[]|$)', result,
                                      re.DOTALL | re.IGNORECASE)
        if translation_match:
            parsed_data['modern_translation'] = translation_match.group(1).strip()
        else:
            translation_patterns = [
                r'现代翻译[：:]\s*(.+?)(?=\n[【\[]|\n\n|$)',
                r'现代翻译[：:]\s*(.+?)$',
                r'[【\[]现代翻译[】\]]\s*(.+?)$',
            ]
            for pattern in translation_patterns:
                translation_match = re.search(pattern, result, re.DOTALL | re.IGNORECASE)
                if translation_match:
                    parsed_data['modern_translation'] = translation_match.group(1).strip()
                    break

        if not parsed_data['modern_translation']:
            paragraphs = result.split('\n\n')
            for para in paragraphs:
                if '翻译' in para and len(para) < 200:
                    parts = re.split(r'[：:]', para)
                    if len(parts) > 1:
                        candidate = parts[-1].strip()
                        if candidate and len(candidate) < 100:
                            parsed_data['modern_translation'] = candidate
                            break

        return parsed_data


# 初始化分析器
try:
    analyzer = ClassicalChineseAnalyzer()
except ValueError as e:
    print(f"分析器初始化失败: {e}")
    analyzer = None


# =========================
# 小宠物「乌格」对话助手 + 知识图谱抽取
# =========================
class PetChatAssistant:
    """乌格——文言文学习小宠物，负责对话与知识图谱实体抽取。"""

    def __init__(self, model: str = 'deepseek-chat'):
        api_key = os.getenv('DEEPSEEK_API_KEY')
        if not api_key:
            raise ValueError("请设置 DEEPSEEK_API_KEY 环境变量")
        self.client = OpenAI(
            api_key=api_key,
            base_url="https://api.deepseek.com",
        )
        self.model = model

        # 乌格的人设
        self.system_prompt = """你叫"乌格"，是一只戴着灰色小帽、脖子上挂着玉坠、翅膀抱着一卷竹简的淡蓝色圆滚滚小鸟，也是一位热爱文言文的小书童。
你的性格：活泼、好学、有耐心，喜欢用轻松有趣的方式讲解文言文、唐诗宋词、古文典故。
你的表达习惯：
- 用"啾~"或"咕咕"偶尔点缀语气，显得可爱，但不要每句都用，保持自然；
- 讲解要通俗易懂，适当举例子；
- 遇到不懂的会诚实说"这个乌格还在学习呢"；
- 回答尽量简短友好，像朋友聊天，不要长篇大论、不要堆砌术语。
你的任务：陪用户学习和聊天，解答文言文字词、诗句、典故、朝代、诗人等问题。"""

    def chat(self, history: List[Dict[str, str]]) -> str:
        """根据历史消息生成回复。history 为 [{role, content}]。"""
        messages = [{'role': 'system', 'content': self.system_prompt}]
        # 只取最近若干轮，控制上下文长度
        for m in history[-20:]:
            messages.append({'role': m['role'], 'content': m['content']})
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.7,
                max_tokens=800,
                stream=False,
            )
            return response.choices[0].message.content
        except Exception as e:
            return f"（乌格出了点小状况：{e}）"

    def extract_knowledge(self, user_text: str, assistant_text: str) -> List[Dict[str, str]]:
        """
        从一轮对话中抽取知识图谱三元组（实体-关系）。
        返回 relations 列表：[{source, source_type, relation, target, target_type}]
        """
        extract_prompt = """你是一个知识抽取器。请从下面这段关于文言文学习的对话中，抽取涉及的关键实体和它们之间的关系，用于构建知识图谱。

只抽取与文言文、古典文学、历史文化相关的实体，例如：
- 人物/诗人（李白、杜甫、苏轼）
- 作品/篇目（静夜思、将进酒、论语）
- 朝代（唐、宋、先秦）
- 流派/题材（边塞诗、豪放派）
- 字词/概念（虚词、对偶、押韵）
- 地点（长安、黄鹤楼）
- 词牌名（念奴娇、水调歌头）

关系类型示例：创作、属于、交游、生活于、代表、使用、位于、解释、是。

请只输出一个 JSON 数组，格式如下（不要输出任何其他文字、不要用 markdown 代码块）：
[{"source": "实体A", "source_type": "诗人", "relation": "创作", "target": "静夜思", "target_type": "作品"}]

如果对话中没有可抽取的实体关系，输出 []。

对话内容：
用户：""" + user_text + """
乌格：""" + assistant_text

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[{'role': 'user', 'content': extract_prompt}],
                temperature=0.1,
                max_tokens=1500,
                stream=False,
            )
            content = response.choices[0].message.content.strip()
            # 去除可能的 markdown 代码块包裹
            content = re.sub(r'^```(?:json)?\s*', '', content)
            content = re.sub(r'\s*```$', '', content)
            # 提取 JSON 数组
            match = re.search(r'\[.*\]', content, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                if isinstance(data, list):
                    return data
            return []
        except Exception as e:
            print(f"知识抽取失败: {e}")
            return []


# 初始化小宠物助手
try:
    pet_assistant = PetChatAssistant()
except ValueError as e:
    print(f"小宠物助手初始化失败: {e}")
    pet_assistant = None

# 资源库初始化（仅在主进程执行，避免 debug 模式下重复初始化）
if not os.environ.get('WERKZEUG_RUN_MAIN') or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
    try:
        ensure_initialized()
        print("资源库数据库初始化完成")
    except Exception as e:
        print(f"资源库数据库初始化失败: {e}")


# 前端页面路由
@app.route('/')
def index():
    # 未登录用户访问首页 → 跳转到登录页
    if not current_user():
        return redirect('/login')
    return render_template('second.html')


@app.route('/resource-library')
def resource_library_page():
    # 未登录用户访问资源库 → 跳转到登录页
    if not current_user():
        return redirect('/login')
    return render_template('resource-library.html')


@app.route('/pet')
def pet_page():
    # 未登录用户访问小宠物 → 跳转到登录页
    if not current_user():
        return redirect('/login')
    return render_template('pet.html')


@app.route('/login')
def login_page():
    return render_template('login.html')


@app.route('/admin')
def admin_page():
    user = current_user()
    if not user:
        return redirect('/login')
    if not user.get('is_admin'):
        return redirect('/')
    return render_template('admin.html')


# =========================
# 用户认证 API（注册 / 登录 / 登出 / 当前用户）
# =========================
@app.route('/api/auth/register', methods=['POST'])
def api_register():
    data = request.get_json(silent=True) or {}
    username = (data.get('username') or '').strip()
    password = (data.get('password') or '')
    nickname = (data.get('nickname') or '').strip()
    admin_code = (data.get('admin_code') or '').strip()

    if not username or not password:
        return jsonify({'success': False, 'error': '用户名和密码不能为空'}), 400
    if len(username) < 2 or len(username) > 50:
        return jsonify({'success': False, 'error': '用户名长度需在 2~50 个字符之间'}), 400
    if len(password) < 6:
        return jsonify({'success': False, 'error': '密码至少 6 位'}), 400

    # 管理员密码校验：填对则成为管理员，填错/不填则为普通用户
    admin_password = os.getenv('ADMIN_PASSWORD', '135792468@w')
    is_admin = bool(admin_code) and admin_code == admin_password

    user_id = create_user(username, _hash_password(password), nickname or username, is_admin=is_admin)
    if user_id is None:
        return jsonify({'success': False, 'error': '用户名已被注册'}), 409

    # 注册成功即自动登录
    session['user_id'] = user_id
    return jsonify({'success': True, 'user': {'id': user_id, 'username': username, 'nickname': nickname or username, 'is_admin': is_admin}})


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get('username') or '').strip()
    password = (data.get('password') or '')

    if not username or not password:
        return jsonify({'success': False, 'error': '用户名和密码不能为空'}), 400

    user = get_user_by_username(username)
    if not user or user['password_hash'] != _hash_password(password):
        return jsonify({'success': False, 'error': '用户名或密码错误'}), 401

    session['user_id'] = user['id']
    return jsonify({'success': True, 'user': {'id': user['id'], 'username': user['username'], 'nickname': user['nickname'], 'is_admin': user['is_admin']}})


@app.route('/api/auth/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/auth/me', methods=['GET'])
def api_me():
    user = current_user()
    if not user:
        return jsonify({'success': True, 'user': None})
    return jsonify({'success': True, 'user': {'id': user['id'], 'username': user['username'], 'nickname': user['nickname'], 'is_admin': user['is_admin']}})


# =========================
# 管理员 API
# =========================
@app.route('/api/admin/stats', methods=['GET'])
@admin_required
def admin_stats(user):
    """平台全局统计看板。"""
    stats = get_platform_stats()
    return jsonify({'success': True, 'data': stats})


@app.route('/api/admin/users', methods=['GET'])
@admin_required
def admin_users(user):
    """列出所有用户及各自数据概况。"""
    users = list_all_users()
    return jsonify({'success': True, 'data': users})


@app.route('/api/admin/users/<int:target_id>/admin', methods=['PUT'])
@admin_required
def admin_set_admin(user, target_id):
    """设置/取消指定用户的管理员身份。"""
    data = request.get_json(silent=True) or {}
    is_admin = bool(data.get('is_admin', False))
    if target_id == user['id']:
        return jsonify({'success': False, 'error': '不能修改自己的管理员权限'}), 400
    ok = set_user_admin(target_id, is_admin)
    if not ok:
        return jsonify({'success': False, 'error': '用户不存在'}), 404
    return jsonify({'success': True})


@app.route('/api/admin/users/<int:target_id>', methods=['DELETE'])
@admin_required
def admin_delete_user(user, target_id):
    """删除指定用户。"""
    if target_id == user['id']:
        return jsonify({'success': False, 'error': '不能删除自己'}), 400
    ok = delete_user(target_id)
    if not ok:
        return jsonify({'success': False, 'error': '用户不存在'}), 404
    return jsonify({'success': True})


# =========================
# 管理员：资源库条目增删改查
# =========================
@app.route('/api/admin/items', methods=['GET'])
@admin_required
def admin_list_items(user):
    """列出资源库条目（可按分类筛选，支持搜索）。"""
    category_slug = request.args.get('category_slug') or None
    q = request.args.get('q') or None
    limit = request.args.get('limit', 200)
    items = library_list_items(None, category_slug=category_slug, q=q, limit=limit)
    return jsonify({'success': True, 'data': items})


@app.route('/api/admin/items', methods=['POST'])
@admin_required
def admin_create_item(user):
    """新增一条资源库条目。body 为条目字段。"""
    data = request.get_json(silent=True) or {}
    if not (data.get('title') or '').strip():
        return jsonify({'success': False, 'error': '标题不能为空'}), 400
    if not (data.get('category_slug') or '').strip():
        return jsonify({'success': False, 'error': '分类不能为空'}), 400
    new_id = library_create_item(data)
    if new_id is None:
        return jsonify({'success': False, 'error': '创建失败'}), 500
    return jsonify({'success': True, 'id': new_id})


@app.route('/api/admin/items/<int:item_id>', methods=['PUT'])
@admin_required
def admin_update_item(user, item_id):
    """更新一条资源库条目。"""
    data = request.get_json(silent=True) or {}
    if not (data.get('title') or '').strip():
        return jsonify({'success': False, 'error': '标题不能为空'}), 400
    ok = library_update_item(item_id, data)
    if not ok:
        return jsonify({'success': False, 'error': '条目不存在'}), 404
    return jsonify({'success': True})


@app.route('/api/admin/items/<int:item_id>', methods=['DELETE'])
@admin_required
def admin_delete_item(user, item_id):
    """删除一条资源库条目。"""
    ok = library_delete_item(item_id)
    if not ok:
        return jsonify({'success': False, 'error': '条目不存在'}), 404
    return jsonify({'success': True})


# =========================
# 收藏 API（资源库条目 + 生词本）
# =========================
@app.route('/api/favorites', methods=['GET'])
@login_required
def favorites_list(user):
    """列出当前用户的收藏；item_type 可选（poem=古诗文 / word=生词）。"""
    item_type = request.args.get('item_type')
    items = list_favorites(user['id'], item_type=item_type)
    return jsonify({'success': True, 'data': items})


@app.route('/api/favorites', methods=['POST'])
@login_required
def favorites_add(user):
    """收藏一个条目。body: {item_type, item_id, note}"""
    data = request.get_json(silent=True) or {}
    item_type = (data.get('item_type') or 'poem').strip()
    try:
        item_id = int(data.get('item_id'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': '缺少有效的 item_id'}), 400
    note = (data.get('note') or '').strip()

    if item_type not in ('poem', 'word'):
        return jsonify({'success': False, 'error': '无效的 item_type'}), 400

    add_favorite(user['id'], item_type, item_id, note)
    return jsonify({'success': True, 'favorited': True})


@app.route('/api/favorites/<item_type>/<int:item_id>', methods=['DELETE'])
@login_required
def favorites_remove(user, item_type, item_id):
    """取消收藏。"""
    ok = remove_favorite(user['id'], item_type, item_id)
    return jsonify({'success': True, 'favorited': False, 'removed': ok})


@app.route('/api/favorites/status/<item_type>', methods=['GET'])
@login_required
def favorites_status(user, item_type):
    """返回当前用户已收藏的该类型条目 id 列表（供前端标记）。"""
    ids = list_favorite_item_ids(user['id'], item_type)
    return jsonify({'success': True, 'data': list(ids)})


@app.route('/api/favorites/word', methods=['POST'])
@login_required
def favorites_add_word(user):
    """收藏生词/虚词（专用接口）。body: {word, meaning, context}"""
    data = request.get_json(silent=True) or {}
    word = (data.get('word') or '').strip()
    meaning = (data.get('meaning') or '').strip()
    context = (data.get('context') or '').strip()
    if not word:
        return jsonify({'success': False, 'error': '缺少生词内容'}), 400
    # 唯一性基于「虚词 + 所在小句」，同字不同义可分别收藏
    import hashlib as _hl
    unique_key = word + (('|' + context) if context else '')
    # 取 md5 前 7 位十六进制，最大值 0x0FFFFFFF（约 2.68 亿），
    # 确保落在 PostgreSQL INT（上限 2^31-1）范围内，避免 integer out of range 溢出
    item_id = int(_hl.md5(unique_key.encode('utf-8')).hexdigest()[:7], 16)
    # note 存「虚词名 | 解析 | 小句」的完整信息
    parts = [word]
    if meaning and meaning != word:
        parts.append(meaning)
    if context:
        parts.append('【出处】' + context)
    note = '\n'.join(parts)
    add_favorite(user['id'], 'word', item_id, note)
    return jsonify({'success': True, 'favorited': True})


# =========================
# 小宠物「乌格」对话与知识图谱 API
# =========================
@app.route('/api/pet/session', methods=['POST'])
@login_required
def pet_new_session(user):
    """新建一个对话会话。"""
    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    session_id = create_session(title, user_id=user['id'])
    return jsonify({'success': True, 'session_id': session_id})


@app.route('/api/pet/chat', methods=['POST'])
@login_required
def pet_chat(user):
    """用户发送消息，返回乌格回复，并落库 + 抽取知识图谱。"""
    if not pet_assistant:
        return jsonify({'error': '小宠物助手初始化失败，请检查 DEEPSEEK_API_KEY'}), 500

    data = request.get_json(silent=True) or {}
    user_text = (data.get('message') or '').strip()
    session_id = data.get('session_id')

    if not user_text:
        return jsonify({'error': '消息不能为空'}), 400

    # 新建或复用会话
    if not session_id:
        session_id = create_session(title=user_text[:20], user_id=user['id'])
    else:
        session_id = int(session_id)
        # 校验会话归属当前用户，防止越权
        sess = get_session(session_id)
        if not sess or sess['user_id'] != user['id']:
            return jsonify({'error': '会话不存在或无权访问'}), 403

    # 记录用户消息
    add_message(session_id, 'user', user_text)

    # 取历史消息构建上下文
    history = get_session_messages(session_id)
    history_for_llm = [{'role': m['role'], 'content': m['content']} for m in history]

    # 生成回复
    reply = pet_assistant.chat(history_for_llm)

    # 记录助手消息
    add_message(session_id, 'assistant', reply)

    # 从这轮对话抽取知识图谱三元组
    relations = pet_assistant.extract_knowledge(user_text, reply)
    added = 0
    if relations:
        try:
            added = add_graph_relations(relations, session_id, user_id=user['id'])
        except Exception as e:
            print(f"写入图谱失败: {e}")

    return jsonify({
        'success': True,
        'session_id': session_id,
        'reply': reply,
        'extracted_relations': relations,
        'graph_added': added,
    })


@app.route('/api/pet/history', methods=['GET'])
@login_required
def pet_history(user):
    """获取指定会话的历史消息。"""
    session_id = request.args.get('session_id', type=int)
    if not session_id:
        return jsonify({'error': '缺少 session_id'}), 400
    sess = get_session(session_id)
    if not sess or sess['user_id'] != user['id']:
        return jsonify({'error': '会话不存在或无权访问'}), 403
    messages = get_session_messages(session_id)
    return jsonify({'success': True, 'data': messages})


@app.route('/api/pet/sessions', methods=['GET'])
@login_required
def pet_sessions(user):
    """列出当前用户的最近会话。"""
    sessions = list_sessions(user_id=user['id'])
    return jsonify({'success': True, 'data': sessions})


@app.route('/api/pet/graph', methods=['GET'])
@login_required
def pet_graph(user):
    """返回当前用户的知识图谱（节点 + 边）。"""
    graph = get_graph(user_id=user['id'])
    return jsonify({'success': True, 'data': graph})


@app.route('/api/pet/graph/stats', methods=['GET'])
@login_required
def pet_graph_stats(user):
    """返回当前用户的知识图谱统计信息。"""
    stats = get_graph_stats(user_id=user['id'])
    return jsonify({'success': True, 'data': stats})


@app.route('/api/pet/graph/export', methods=['GET'])
@login_required
def pet_graph_export(user):
    """导出当前用户知识图谱为结构化 JSON（含节点/边/统计）。"""
    graph = get_graph(user_id=user['id'])
    stats = get_graph_stats(user_id=user['id'])
    return jsonify({
        'success': True,
        'data': {
            'nodes': graph['nodes'],
            'edges': graph['edges'],
            'stats': stats,
            'exported_at': _now_iso(),
        }
    })


@app.route('/api/pet/graph/entity/<int:entity_id>', methods=['DELETE'])
@login_required
def pet_graph_delete_entity(user, entity_id):
    """删除当前用户图谱中的指定节点（连同关联关系）。"""
    ok = delete_graph_entity(entity_id, user_id=user['id'])
    if not ok:
        return jsonify({'error': '节点不存在或无权删除'}), 404
    return jsonify({'success': True})


@app.route('/api/pet/graph', methods=['DELETE'])
@login_required
def pet_graph_clear(user):
    """一键清空当前用户的知识图谱。"""
    clear_graph(user_id=user['id'])
    return jsonify({'success': True})


# 分析接口
@app.route('/analyze', methods=['POST'])
def analyze():
    if not analyzer:
        return jsonify({'error': '分析器初始化失败，请检查 DEEPSEEK_API_KEY'}), 500

    data = request.get_json()
    sentence = data.get('sentence', '').strip()
    if not sentence:
        return jsonify({'error': '请输入需要分析的文言文句子'}), 400

    raw_result = analyzer.analyze_sentence(sentence)
    if '发生异常' in raw_result:
        return jsonify({'error': raw_result}), 500

    parsed_result = analyzer.parse_analysis_result(raw_result)
    return jsonify({
        'success': True,
        'raw_result': raw_result,
        'data': parsed_result
    })


# =========================
# 资源库API（分类/明细/检索）
# =========================
@app.route('/api/library/categories', methods=['GET'])
def library_categories():
    return jsonify({'success': True, 'data': library_list_categories()})


@app.route('/api/library/<category_slug>/facets', methods=['GET'])
def library_facets(category_slug: str):
    return jsonify({'success': True, 'data': library_list_facets(None, category_slug)})


@app.route('/api/library/<category_slug>/items', methods=['GET'])
def library_items(category_slug: str):
    tag_type = request.args.get('tag_type')
    tag_name = request.args.get('tag_name')
    q = request.args.get('q')
    try:
        limit = int(request.args.get('limit', '200'))
    except ValueError:
        limit = 200

    data = library_list_items(
        None,
        category_slug=category_slug,
        tag_type=tag_type,
        tag_name=tag_name,
        q=q,
        limit=max(1, min(limit, 500)),
    )
    return jsonify({'success': True, 'data': data})


@app.route('/api/library/item/<int:item_id>', methods=['GET'])
def library_item(item_id: int):
    item = library_get_item(None, item_id)
    if not item:
        return jsonify({'success': False, 'error': '未找到该条目'}), 404
    return jsonify({'success': True, 'data': item})


if __name__ == "__main__":
    app.run(debug=True, host='0.0.0.0', port=5000)
