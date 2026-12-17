import streamlit as st
import dashscope
import uuid
import tempfile
import os
import io
import time
import threading
from PIL import Image
from datetime import date

# ==========================================
# 1. 页面配置
# ==========================================
st.set_page_config(
    page_title="弥界 MiJie",
    page_icon="🪐",
    layout="centered"
)

# ==========================================
# 2. 紫色科幻风 CSS
# ==========================================
st.markdown("""
<style>
    .stApp {
        background: linear-gradient(135deg, #0f0c29 0%, #302b63 50%, #24243e 100%);
        color: #e0c3fc;
    }

    /* 锁死整个页面背景，防止边缘露白 */
    html, body, [data-testid="stAppViewContainer"], .stApp {
        background: linear-gradient(135deg, #0f0c29 0%, #302b63 50%, #24243e 100%) !important;
    }

    /* 彻底隐藏 Streamlit 顶部默认白条/Header */
    header[data-testid="stHeader"] {
        display: none !important;
        height: 0 !important;
        background: transparent !important;
    }

    [data-testid="stToolbar"] {
        display: none !important;
    }

    footer {
        display: none !important;
    }

    #MainMenu {
        visibility: hidden;
    }

    /* 减少顶部多余留白 */
    .block-container {
        padding-top: 1.5rem !important;
    }

    h1 {
        color: #ffffff !important;
        text-shadow: 0 0 10px #9b59b6, 0 0 20px #8e44ad, 0 0 40px #8e44ad;
        text-align: center;
        letter-spacing: 3px;
        font-weight: 800;
    }

    .subtitle {
        text-align: center;
        color: #b19cd9;
        font-size: 1.05em;
        margin-bottom: 28px;
        letter-spacing: 1px;
    }

    .glass-card {
        background: rgba(155, 89, 182, 0.12);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(155, 89, 182, 0.35);
        border-radius: 18px;
        padding: 22px;
        text-align: center;
        box-shadow: 0 8px 32px rgba(0,0,0,0.35);
        transition: all 0.3s ease;
    }

    .glass-card:hover {
        transform: translateY(-5px);
        box-shadow: 0 12px 40px rgba(155, 89, 182, 0.55);
        border: 1px solid rgba(155, 89, 182, 0.8);
    }

    .stButton > button {
        background: linear-gradient(90deg, #8e44ad, #9b59b6);
        color: white;
        border: none;
        border-radius: 20px;
        padding: 10px 25px;
        font-weight: bold;
        width: 100%;
    }

    .stButton > button:hover {
        box-shadow: 0 0 15px #9b59b6;
        border: none;
    }

    /* 修复深色背景下输入框标签看不清 */
    label, .stTextInput label, [data-testid="stWidgetLabel"] p {
        color: #e0c3fc !important;
    }
</style>
""", unsafe_allow_html=True)


# ==========================================
# 3. 配置读取
# ==========================================
def get_config(key, default=None):
    if key in os.environ:
        return os.environ[key]
    try:
        return st.secrets[key]
    except Exception:
        return default


def get_int_config(key, default):
    try:
        return int(get_config(key, default))
    except Exception:
        return default


DASHSCOPE_API_KEY = get_config("DASHSCOPE_API_KEY")
EE_APP_ID = get_config("EE_APP_ID")
MECH_APP_ID = get_config("MECH_APP_ID", "")
VISION_MODEL = get_config("VISION_MODEL", "qwen-vl-ocr")
ACCESS_PASSWORD = get_config("ACCESS_PASSWORD", "mijie2026")
APP_ENABLED = str(get_config("APP_ENABLED", "true")).lower() == "true"

# 每会话额度（刷新会重置，仅体验限制）
DAILY_QUESTION_LIMIT = get_int_config("DAILY_QUESTION_LIMIT", 5)
DAILY_IMAGE_LIMIT = get_int_config("DAILY_IMAGE_LIMIT", 1)
DAILY_TOKEN_LIMIT = get_int_config("DAILY_TOKEN_LIMIT", 15000)

# 全站每日额度
GLOBAL_DAILY_QUESTION_LIMIT = get_int_config("GLOBAL_DAILY_QUESTION_LIMIT", 50)
GLOBAL_DAILY_IMAGE_LIMIT = get_int_config("GLOBAL_DAILY_IMAGE_LIMIT", 10)
GLOBAL_DAILY_TOKEN_LIMIT = get_int_config("GLOBAL_DAILY_TOKEN_LIMIT", 60000)

# 在线人数限制
MAX_ONLINE_USERS = get_int_config("MAX_ONLINE_USERS", 15)
ONLINE_TIMEOUT_SECONDS = get_int_config("ONLINE_TIMEOUT_SECONDS", 300)

if not DASHSCOPE_API_KEY or not EE_APP_ID:
    st.error("请先配置 DASHSCOPE_API_KEY 和 EE_APP_ID")
    st.stop()

dashscope.api_key = DASHSCOPE_API_KEY

AI_CONFIG = {
    "电工电子": {
        "app_id": EE_APP_ID,
        "icon": "⚡",
        "desc": "电路分析、模电数电、电机学答疑与解题",
        "enabled": bool(EE_APP_ID)
    },
    "工程力学": {
        "app_id": MECH_APP_ID,
        "icon": "⚙️",
        "desc": "理论力学、材料力学受力分析与图解",
        "enabled": bool(MECH_APP_ID)
    }
}


# ==========================================
# 4. 全局状态
# ==========================================
@st.cache_resource
def get_global_state():
    return {
        "date": date.today().isoformat(),
        "total_questions": 0,
        "total_images": 0,
        "total_tokens": 0,
    }


def reset_global_if_needed(gs):
    today = date.today().isoformat()
    if gs.get("date") != today:
        gs["date"] = today
        gs["total_questions"] = 0
        gs["total_images"] = 0
        gs["total_tokens"] = 0


# ==========================================
# 4.1 在线人数注册表
# ==========================================
@st.cache_resource
def get_online_registry():
    return {
        "lock": threading.Lock(),
        "users": {}
    }


def check_and_register_online():
    registry = get_online_registry()
    now = time.time()

    if "visitor_id" not in st.session_state:
        st.session_state.visitor_id = str(uuid.uuid4())

    vid = st.session_state.visitor_id

    with registry["lock"]:
        expired = [
            k for k, ts in registry["users"].items()
            if now - ts > ONLINE_TIMEOUT_SECONDS
        ]
        for k in expired:
            registry["users"].pop(k, None)

        if vid in registry["users"]:
            registry["users"][vid] = now
            return True, len(registry["users"])

        if len(registry["users"]) >= MAX_ONLINE_USERS:
            return False, len(registry["users"])

        registry["users"][vid] = now
        return True, len(registry["users"])


# ==========================================
# 5. Session State
# ==========================================
if "page" not in st.session_state:
    st.session_state.page = "gate"
if "current_ai" not in st.session_state:
    st.session_state.current_ai = None
if "messages" not in st.session_state:
    st.session_state.messages = []
if "chat_session_id" not in st.session_state:
    st.session_state.chat_session_id = None

if "daily_count" not in st.session_state:
    st.session_state.daily_count = 0
if "daily_image_count" not in st.session_state:
    st.session_state.daily_image_count = 0
if "daily_token_used" not in st.session_state:
    st.session_state.daily_token_used = 0
if "limit_date" not in st.session_state:
    st.session_state.limit_date = date.today()

if st.session_state.limit_date != date.today():
    st.session_state.daily_count = 0
    st.session_state.daily_image_count = 0
    st.session_state.daily_token_used = 0
    st.session_state.limit_date = date.today()


# ==========================================
# 6. 图片压缩
# ==========================================
def compress_image(uploaded_file, max_size=1280):
    img = Image.open(uploaded_file)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    img.thumbnail((max_size, max_size))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


# ==========================================
# 7. Token 用量提取
# ==========================================
def get_usage_tokens(response):
    total = 0
    try:
        usage = getattr(response, "usage", None)
        if usage is not None:
            if isinstance(usage, dict):
                total = usage.get("total_tokens") or (
                    usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                )
            else:
                total = getattr(usage, "total_tokens", 0) or (
                    getattr(usage, "input_tokens", 0) + getattr(usage, "output_tokens", 0)
                )
    except Exception:
        total = 0
    return int(total or 0)


# ==========================================
# 8. 流式视觉识别
# ==========================================
def stream_extract_image_info(image_bytes, ai_type="电工电子"):
    tmp_dir = tempfile.gettempdir()
    with tempfile.NamedTemporaryFile(
        delete=False, suffix=".jpg", dir=tmp_dir
    ) as tmp:
        tmp.write(image_bytes)
        tmp_path = tmp.name

    total_tokens = 0

    try:
        messages = [
            {
                "role": "user",
                "content": [
                    {"image": f"file://{tmp_path}"},
                    {
                        "text": (
                            f"请识别图片中的{ai_type}题目内容。要求：\n"
                            "1. 完整提取题目文字、数字、单位、公式；\n"
                            "2. 如果有电路图或受力图，请详细描述图中的元件、连接关系、受力方向、作用点、符号；\n"
                            "3. 不要直接给出答案，只输出提取到的题目信息。"
                        )
                    }
                ]
            }
        ]

        responses = dashscope.MultiModalConversation.call(
            model=VISION_MODEL,
            messages=messages,
            stream=True,
            incremental_output=True
        )

        for response in responses:
            tokens = get_usage_tokens(response)
            if tokens > 0:
                total_tokens = max(total_tokens, tokens)

            if getattr(response, "status_code", 500) != 200:
                code = getattr(response, "code", "Unknown")
                message = getattr(response, "message", "")
                yield f"图片识别失败：{code} - {message}"
                continue

            content = response.output.choices[0].message.content
            for item in content:
                if isinstance(item, dict) and "text" in item:
                    yield item["text"]

    except Exception as e:
        yield f"图片识别失败：{e}"

    finally:
        st.session_state.last_image_tokens = total_tokens
        try:
            os.remove(tmp_path)
        except Exception:
            pass


# ==========================================
# 9. 流式调用百炼应用
# ==========================================
def stream_bailian_app(app_id, prompt):
    if not st.session_state.get("chat_session_id"):
        st.session_state.chat_session_id = str(uuid.uuid4())

    total_tokens = 0

    try:
        responses = dashscope.Application.call(
            app_id=app_id,
            prompt=prompt,
            session_id=st.session_state.chat_session_id,
            stream=True,
            incremental_output=True
        )

        for response in responses:
            tokens = get_usage_tokens(response)
            if tokens > 0:
                total_tokens = max(total_tokens, tokens)

            if getattr(response, "status_code", 500) != 200:
                code = getattr(response, "code", "Unknown")
                message = getattr(response, "message", "")
                yield f"百炼应用调用失败：{code} - {message}"
                continue

            output = getattr(response, "output", None)
            text = getattr(output, "text", None) if output is not None else None
            if text:
                yield text

    except Exception as e:
        yield f"百炼应用调用失败：{e}"

    finally:
        st.session_state.last_tokens = total_tokens


# ==========================================
# 10. 门禁页
# ==========================================
def render_gate():
    st.markdown("<h1>🪐 弥界 MiJie</h1>", unsafe_allow_html=True)
    st.markdown("<div class='subtitle'>请输入访问口令进入弥界</div>", unsafe_allow_html=True)

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        password = st.text_input("访问口令", type="password")
        if st.button("进入弥界"):
            if password == ACCESS_PASSWORD:
                st.session_state.page = "home"
                st.rerun()
            else:
                st.error("口令不正确")


# ==========================================
# 11. 首页
# ==========================================
def render_home():
    st.markdown("<h1>🪐 弥界 MiJie</h1>", unsafe_allow_html=True)
    st.markdown(
        "<div class='subtitle'>垂直ai平台</div>",
        unsafe_allow_html=True
    )

    col1, col2 = st.columns(2)

    with col1:
        st.markdown(f"""
        <div class='glass-card'>
            <h2>{AI_CONFIG["电工电子"]["icon"]}</h2>
            <h3>电工电子 AI</h3>
            <p style='color:#b19cd9;'>{AI_CONFIG["电工电子"]["desc"]}</p>
        </div>
        """, unsafe_allow_html=True)
        st.write("")
        if st.button("进入电工电子领域 →", key="btn_ee"):
            st.session_state.current_ai = "电工电子"
            st.session_state.messages = []
            st.session_state.chat_session_id = str(uuid.uuid4())
            st.session_state.page = "chat"
            st.rerun()

    with col2:
        st.markdown(f"""
        <div class='glass-card'>
            <h2>{AI_CONFIG["工程力学"]["icon"]}</h2>
            <h3>工程力学 AI</h3>
            <p style='color:#b19cd9;'>{AI_CONFIG["工程力学"]["desc"]}</p>
        </div>
        """, unsafe_allow_html=True)
        st.write("")
        if AI_CONFIG["工程力学"]["enabled"]:
            if st.button("进入工程力学领域 →", key="btn_mech"):
                st.session_state.current_ai = "工程力学"
                st.session_state.messages = []
                st.session_state.chat_session_id = str(uuid.uuid4())
                st.session_state.page = "chat"
                st.rerun()
        else:
            if st.button("工程力学 AI（即将上线）", key="btn_mech_soon"):
                st.info("该领域正在接入中，敬请期待。")


# ==========================================
# 12. 聊天页
# ==========================================
def render_chat():
    ai_type = st.session_state.current_ai
    config = AI_CONFIG[ai_type]
    app_id = config["app_id"]

    if not config["enabled"] or not app_id:
        st.warning("该领域尚未上线。")
        if st.button("← 返回大厅"):
            st.session_state.page = "home"
            st.rerun()
        return

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← 返回大厅"):
            st.session_state.page = "home"
            st.session_state.current_ai = None
            st.session_state.messages = []
            st.session_state.chat_session_id = None
            st.rerun()
    with col2:
        st.markdown(
            f"<h3 style='text-align:right; color:#9b59b6;'>当前连接：{ai_type} AI</h3>",
            unsafe_allow_html=True
        )

    st.divider()

    gs = get_global_state()
    reset_global_if_needed(gs)

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    chat_value = st.chat_input(
        f"向 {ai_type} AI 提问，或上传图片解题...",
        accept_file=True,
        file_type=["jpg", "jpeg", "png"]
    )

    if not chat_value:
        return

    user_text = (getattr(chat_value, "text", "") or "").strip()
    uploaded_files = getattr(chat_value, "files", None) or []
    image_file = uploaded_files[0] if uploaded_files else None

    if not user_text and not image_file:
        return

    # ===== 额度检查 =====
    if st.session_state.daily_count >= DAILY_QUESTION_LIMIT:
        st.warning("⚠️ 非常抱歉，今日额度已达上限，感谢你对弥界的支持，请明天再来。")
        return

    if st.session_state.daily_token_used >= DAILY_TOKEN_LIMIT:
        st.warning("⚠️ 非常抱歉，今日 Token 估算额度已用完，感谢你对弥界的支持，请明天再来。")
        return

    if gs["total_questions"] >= GLOBAL_DAILY_QUESTION_LIMIT:
        st.warning("⚠️ 非常抱歉，今日全站额度已用完，感谢你对弥界的支持，请明天再来。")
        return

    if gs["total_tokens"] >= GLOBAL_DAILY_TOKEN_LIMIT:
        st.warning("⚠️ 非常抱歉，今日全站额度已用完，感谢你对弥界的支持，请明天再来。")
        return

    will_process_image = image_file is not None

    if will_process_image and st.session_state.daily_image_count >= DAILY_IMAGE_LIMIT:
        st.warning("⚠️ 非常抱歉，今日图片解题次数已达上限，感谢你对弥界的支持，请明天再来。")
        return

    if will_process_image and gs["total_images"] >= GLOBAL_DAILY_IMAGE_LIMIT:
        st.warning("⚠️ 非常抱歉，全站今日图片解题总次数已达上限，感谢你对弥界的支持，请明天再来。")
        return

    display_parts = []
    if user_text:
        display_parts.append(user_text)
    if will_process_image:
        display_parts.append("【已上传题目图片】")

    display_content = "\n".join(display_parts)

    with st.chat_message("user"):
        st.markdown(display_content)

    st.session_state.messages.append(
        {"role": "user", "content": display_content}
    )

    with st.chat_message("assistant"):
        image_info = ""
        total_tokens_this_turn = 0
        image_failed = False

        if will_process_image:
            try:
                compressed_bytes = compress_image(image_file)

                st.markdown("**图片识别结果：**")
                image_info = st.write_stream(
                    stream_extract_image_info(compressed_bytes, ai_type)
                ) or ""
                st.markdown("---")

                total_tokens_this_turn += int(
                    st.session_state.get("last_image_tokens", 0)
                )

                st.session_state.daily_image_count += 1
                gs["total_images"] += 1

                if "图片识别失败" in image_info:
                    image_failed = True

            except Exception as e:
                image_info = f"图片处理失败：{e}"
                image_failed = True

        if image_failed:
            answer = "图片识别失败，请重新拍摄更清晰的图片，或改用文字提问。"
            st.markdown("**弥界解答：**")
            st.markdown(answer)
        else:
            if image_info:
                final_prompt = (
                    f"用户文字问题：{user_text if user_text else '无'}\n\n"
                    f"图片识别到的题目信息：\n{image_info}\n\n"
                    f"请结合{ai_type}知识库资料进行解答。"
                )
            else:
                final_prompt = user_text if user_text else "请解答图片中的题目。"

            st.markdown("**弥界解答：**")
            answer = st.write_stream(
                stream_bailian_app(app_id, final_prompt)
            ) or ""

            total_tokens_this_turn += int(st.session_state.get("last_tokens", 0))

            st.session_state.daily_count += 1
            st.session_state.daily_token_used += total_tokens_this_turn
            gs["total_questions"] += 1
            gs["total_tokens"] += total_tokens_this_turn

    assistant_content = ""
    if image_info:
        assistant_content += f"**图片识别结果：**\n\n{image_info}\n\n---\n\n"
    assistant_content += f"**弥界解答：**\n\n{answer}"

    st.session_state.messages.append(
        {"role": "assistant", "content": assistant_content}
    )
    st.rerun()


# ==========================================
# 13. 路由
# ==========================================
if not APP_ENABLED:
    st.markdown("<h1>🪐 弥界 MiJie</h1>", unsafe_allow_html=True)
    st.warning("非常抱歉，今日全站额度已用完，感谢你对弥界的支持，请明天再来。")
    st.stop()

online_ok, current_online = check_and_register_online()

if not online_ok:
    st.markdown("<h1>🪐 弥界 MiJie</h1>", unsafe_allow_html=True)
    st.warning("当前在线人数已达上限，请稍后再试。")
    st.stop()

if st.session_state.page == "gate":
    render_gate()
elif st.session_state.page == "home":
    render_home()
elif st.session_state.page == "chat":
    render_chat()