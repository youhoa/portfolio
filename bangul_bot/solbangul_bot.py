import discord
from discord.ext import commands
from discord import app_commands

from time import time, localtime, strftime
import random
import asyncio
import json
import os
import sqlite3

from helpers import logUtils as log
from helpers.config import conf


user_timers: dict[int, asyncio.Task] = {}
st = int(time()) #시작 시간
conf = conf("bangul_config.json") #config.json 에서 설정을 가져옴
token = conf["DISCORD_BOT_TOKEN"] #봇 토큰을 config.json 에서 가져옴
prefix = conf["PREFIX"] #prefix 를 config.json 에서 가져옴
DEV_ID = conf["DEV_ID"] #DEV_ID 를 config.json 에서 가져옴

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True
intents.dm_messages = True
intents.messages = intents.guilds = intents.guild_messages = intents.voice_states = True #한번에 True

bot = commands.Bot(command_prefix=prefix, intents=intents, help_command=None)

creator = None
async def fetchOwner(): global creator; creator = await bot.fetch_user(DEV_ID)

@bot.event
async def on_ready():
    log.info(f"봇 {bot.user} (ID: {bot.user.id})가 실행되었습니다!")

    await bot.change_presence(status=discord.Status.online, activity=discord.Activity(
        type=discord.ActivityType.playing, #봇의 상태가 하는중 으로 지정
        name='지나가는 솔방울 하나' #봇의 상태 메시지
    ))
    await fetchOwner() #개발자 정보를 봇 시작과 함께 가져옴

    #슬래시 커맨드
    try:
        synced = await bot.tree.sync()  # 슬래시 커맨드 동기화
        print(f"슬래시 명령어 {len(synced)}개 동기화 완료!")
    except Exception as e:
        print(f"슬래시 커맨드 동기화 오류: {e}")

#봇 디엠
@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    if isinstance(message.channel, discord.DMChannel):
        log.info(f"DM 메시지 받음: {message.content} (보낸 사람: {message.author})")

        if not creator:
            await fetchOwner()

        await creator.send(f"📩 새로운 DM:\n```\n{message.content}\n```\n보낸 사람: {message.author}")

    if bot.user in message.mentions:
        log.info(f"봇 멘션됨: {message.content} (보낸 사람: {message.author})")
        if not creator:
            await fetchOwner()

        await creator.send(f"📣 봇 멘션 알림:\n```\n{message.content}\n```\n보낸 사람: {message.author}")

    await bot.process_commands(message)


    #도움말 !help
# 공통 동작을 함수로 분리
async def send_help_embed(ctx_or_interaction, is_slash=False):
    embed = discord.Embed(
        title="명령어",
        color=0xffffff
    )
    embed.set_author(name=bot.user, icon_url=bot.user.avatar.url)
    embed.set_thumbnail(url=bot.user.avatar.url)

    embed.add_field(name=f"{prefix}help (h)", value="명령어를 보여줍니다.")
    embed.add_field(name=f"{prefix}접수", value="접수를 합니다")
    embed.add_field(name=f"{prefix}삭제", value="접수를 취소합니다")
    embed.add_field(name=f"{prefix}검색", value="환자를 검색합니다")


    embed.timestamp = ctx_or_interaction.created_at if is_slash else discord.utils.utcnow()

    if is_slash:
        await ctx_or_interaction.response.send_message(embed=embed)
    else:
        await ctx_or_interaction.reply(embed=embed)
@bot.command(name="help", aliases=["h", "도움말"])
async def help_command(ctx):
    await send_help_embed(ctx, is_slash=False)

# 슬래시 명령어
@bot.tree.command(name="도움말", description="명령어를 보여드립니다.")
async def 도움말(interaction: discord.Interaction):
    await send_help_embed(interaction, is_slash=True)


DB_FILE = r"C:\Users\youhoa\Desktop\유화\20250613\portfolio\bangul_bot\환자 기록 보관소.db"


# ==========================================
# [함수 파트] DB 연동 및 알림 발송 로직
# ==========================================

def save_notice_channel(guild_id, channel_id):
    """서버별 알림 채널 설정을 DB에 저장하거나 변경하는 함수 (테이블 자동 생성 포함)"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # [안전장치] notice_channels 테이블이 없으면 여기서 즉시 생성합니다.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notice_channels (
            guild_id INTEGER PRIMARY KEY,
            channel_id INTEGER
        )
    """)
    
    # 데이터를 삽입하거나 업데이트합니다.
    cursor.execute("""
        INSERT INTO notice_channels (guild_id, channel_id) VALUES (?, ?)
        ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id
    """, (guild_id, channel_id))
    
    conn.commit()
    conn.close()

def get_notice_channel(guild_id):
    """DB에서 해당 서버의 알림 채널 ID를 불러오는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT channel_id FROM notice_channels WHERE guild_id = ?", (guild_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

async def send_registration_notice(guild: discord.Guild, user: discord.User, embed: discord.Embed):
    """지정된 알림 채널이 있다면 프로필 등록 알림을 전송하는 핵심 함수"""
    if not guild:
        return
        
    # 1. 현재 서버에 설정된 알림 채널 ID를 DB에서 가져옴
    channel_id = get_notice_channel(guild.id)
    
    if channel_id:
        # 2. ID를 바탕으로 실제 채널 객체를 획득
        channel = guild.get_channel(channel_id)
        if channel:
            # 3. 해당 채널로 멘션 문구와 프로필 임베드를 전송
            await channel.send(content=f"📢 {user.mention} 님이 접수(수정)을/를 완료했습니다!", embed=embed)


# ==========================================
# [명령어 파트] 알림 채널 설정 (관리자 전용)
# ==========================================

# [슬래시] /알림채널설정 [채널]
@bot.tree.command(name="알림채널설정", description="접수 알림을 받을 채널을 지정합니다. (관리자 권한 필요)")
@app_commands.checks.has_permissions(manage_channels=True) # 채널 관리 권한이 있는 사람만 가능
async def set_channel_slash(interaction: discord.Interaction, 채널: discord.TextChannel):
    save_notice_channel(interaction.guild.id, 채널.id)
    await interaction.response.send_message(f"📢 접수 알림 채널이 {채널.mention}(으)로 설정되었습니다.", ephemeral=True)

# [접두사] !알림채널설정 #채널이름
@bot.command(name="알림채널설정")
@commands.has_permissions(manage_channels=True) # 채널 관리 권한이 있는 사람만 가능
async def set_channel_prefix(ctx, 채널: discord.TextChannel):
    save_notice_channel(ctx.guild.id, 채널.id)
    await ctx.send(f"📢 접수 알림 채널이 {채널.mention}(으)로 설정되었습니다.")

# ==========================================
# 0. 데이터베이스 초기화 함수
# ==========================================
def init_db():
    """봇 실행 시 데이터베이스 파일과 테이블을 생성하는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id INTEGER PRIMARY KEY,
            name TEXT,
            twitter TEXT,
            gender TEXT,
            age TEXT,
            memo TEXT
        )
    """)
    conn.commit()
    conn.close()

def save_user_profile(user_id, name, twitter, gender, age, memo):
    """유저 데이터를 DB에 저장하거나 업데이트(Upsert)하는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO user_profiles (user_id, name, twitter, gender, age, memo)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            name=excluded.name,
            twitter=excluded.twitter,
            gender=excluded.gender,
            age=excluded.age,
            memo=excluded.memo
    """, (user_id, name, twitter, gender, age, memo))
    conn.commit()
    conn.close()

def delete_user_profile(user_id):
    """DB에서 유저 데이터를 삭제하는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_profiles WHERE user_id = ?", (user_id,))
    # 실제로 데이터가 삭제되었는지 확인하기 위해 영향을 받은 행의 개수를 가져옵니다.
    changes = conn.total_changes
    conn.commit()
    conn.close()
    return changes > 0

def get_user_profile(user_id):
    """DB에서 유저 데이터를 가져오는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT name, twitter, gender, age, memo FROM user_profiles WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return {
            "name": row[0],
            "twitter": row[1],
            "gender": row[2],
            "age": row[3],
            "memo": row[4]
        }
    return None

# --- 공통 임베드 생성 함수 ---
def create_profile_embed(user: discord.User, data: dict) -> discord.Embed:
    embed = discord.Embed(
        title=f"👤 {data['name']} 님의 프로필",
        color=0xffffff
    )
    embed.set_thumbnail(url=user.display_avatar.url)
    
    twitter_id = data['twitter'].replace("@", "")
    twitter_link = f"[{data['twitter']}](https://x.com/{twitter_id})"
    
    embed.add_field(name="트위터", value=twitter_link, inline=True)
    embed.add_field(name="성별", value=data['gender'], inline=True)
    embed.add_field(name="나이", value=data['age'], inline=True)
    embed.add_field(name="성향", value=data['memo'], inline=False)
    embed.set_footer(text=f"ID: {user.id}")
    return embed


@bot.event
async def on_ready():
    # 1. 기존 init_db() 호출
    init_db() 
    
    # 2. [임시 추가] 테이블 강제 생성 로직
    import sqlite3
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notice_channels (
            guild_id INTEGER PRIMARY KEY,
            channel_id INTEGER
        )
    """)
    conn.commit()
    conn.close()
    print("📢 notice_channels 테이블 생성 확인 완료!")
    
    print(f"로그인 완료: {bot.user.name}")
    try:
        synced = await bot.tree.sync()
        print(f"{len(synced)}개의 슬래시 명령어 동기화 완료.")
    except Exception as e:
        print(f"동기화 에러: {e}")


# ==========================================
# 1. 정보 등록 기능 (등록 / /등록) - 임베드 출력 추가 버전
# ==========================================

# [슬래시] 등록
@bot.tree.command(name="접수", description="접수를 합니다")
@app_commands.describe(이름="이름", 트위터="트위터 아이디 (@ 제외 가능)", 성별="성별", 나이="나이", 성향="자신의 성향")
async def register_slash(interaction: discord.Interaction, 이름: str, 트위터: str, 성별: str, 나이: str, 성향: str):
    # 1. DB에 데이터 저장
    save_user_profile(interaction.user.id, 이름, 트위터, 성별, 나이, 성향)
    
    # 2. 방금 받은 데이터로 딕셔너리 구성 후 임베드 생성
    current_data = {
        "name": 이름, "twitter": 트위터, "gender": 성별, "age": 나이, "memo": 성향
    }
    embed = create_profile_embed(interaction.user, current_data)
    color=0xffff
    
    # 3. 등록 완료 메시지와 함께 임베드 전송 (본인만 보게 하려면 ephemeral=True 유지, 모두가 보게 하려면 제거)
    await interaction.response.send_message("✅ 입원 절차가 완료되었습니다. 편하게 대화하며 즐겨주세요.", embed=embed, ephemeral=True)
    await send_registration_notice(interaction.guild, interaction.user, embed)

# [접두사] 등록 (!등록 이름 트위터 성별 나이 자유란)
@bot.command(name="접수")
async def register_prefix(ctx, 이름: str, 트위터: str, 성별: str, 나이: str, *, 성향: str):
    # 1. DB에 데이터 저장
    save_user_profile(ctx.author.id, 이름, 트위터, 성별, 나이, 성향)
    
    # 2. 방금 받은 데이터로 딕셔너리 구성 후 임베드 생성
    current_data = {
        "name": 이름, "twitter": 트위터, "gender": 성별, "age": 나이, "memo": 성향
    }
    embed = create_profile_embed(ctx.author, current_data)
    
    # 3. 채널에 등록 완료 알림과 임베드 함께 전송
    await ctx.send(content=f"✅ 입원 절차가 완료되었습니다. 편하게 대화하며 즐겨주세요.", embed=embed)
    await send_registration_notice(ctx.guild, ctx.author, embed)

# ==========================================
# 2. 유저 검색 기능 (검색 / /검색)
# ==========================================

# [슬래시] 검색
@bot.tree.command(name="검색", description="접수한 환자의 프로필을 검색합니다.")
@app_commands.describe(유저="검색할 환자를 선택하거나 멘션하세요")
async def search_slash(interaction: discord.Interaction, 유저: discord.User):
    data = get_user_profile(유저.id)
    if data:
        embed = create_profile_embed(유저, data)
        await interaction.response.send_message(embed=embed)
    else:
        await interaction.response.send_message("❌ 해당 환자는 접수를 하지 않았습니다.", ephemeral=True)

# [접두사] 검색 (!검색 @유저)
@bot.command(name="검색")
async def search_prefix(ctx, 유저: discord.User = None):
    target_user = 유저 if 유저 else ctx.author
    data = get_user_profile(target_user.id)
    
    if data:
        embed = create_profile_embed(target_user, data)
        await ctx.send(embed=embed)
    else:
        await ctx.send(f"❌ {target_user.mention}님은 접수를 하지 않았습니다.")


# ==========================================
# 3. 정보 삭제 기능 (삭제 / /삭제)
# ==========================================

# [슬래시] 삭제
@bot.tree.command(name="삭제", description="접수한 자신의 개인정보를 접수처에서 삭제합니다.")
async def delete_slash(interaction: discord.Interaction):
    did_delete = delete_user_profile(interaction.user.id)
    
    if did_delete:
        await interaction.response.send_message("🗑️ 접수하신 정보가 성공적으로 삭제되었습니다.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ 접수하신 환자 기록이 없습니다.", ephemeral=True)

# [접두사] 삭제 (!삭제)
@bot.command(name="삭제")
async def delete_prefix(ctx):
    did_delete = delete_user_profile(ctx.author.id)
    
    if did_delete:
        await ctx.send(f"🗑️ {ctx.author.mention}님의 접수하신 정보가 성공적으로 삭제되었습니다.")
    else:
        await ctx.send(f"❌ {ctx.author.mention}님이 접수하신 기록이 없습니다.")

bot.run (token)