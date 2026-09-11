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
    embed.add_field(name=f"{prefix}역할설정 (관리자전용)", value="접수 시 자동 부여될 역할설정을 할수있습니다")
    embed.add_field(name=f"{prefix}알림채널설정   (관리자전용)", value="접수 알림을 받을 채널을 지정합니다")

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


# raw string(r"...") 사용으로 경로 오류 방지
DB_FILE = r"C:\Users\youhoa\Desktop\유화\20250613\portfolio\bangul_bot\환자 기록 보관소.db"




# ==========================================
# [함수 파트] DB 연동 및 알림 / 역할 부여 로직
# ==========================================

def init_db():
    """봇 실행 시 데이터베이스 파일과 테이블을 초기화하는 함수"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # 1. 유저 프로필 테이블 (guild_id + user_id 복합키)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_profiles (
            guild_id INTEGER,
            user_id INTEGER,
            name TEXT,
            twitter TEXT,
            gender TEXT,
            age TEXT,
            memo TEXT,
            PRIMARY KEY (guild_id, user_id)
        )
    """)

    # 구버전 DB 호환용: guild_id 컬럼 존재 여부 체크 후 없으면 추가
    cursor.execute("PRAGMA table_info(user_profiles)")
    columns = [column[1] for column in cursor.fetchall()]
    if 'guild_id' not in columns:
        cursor.execute("ALTER TABLE user_profiles ADD COLUMN guild_id INTEGER DEFAULT 0")
    
    # 2. 서버별 알림 채널 테이블
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notice_channels (
            guild_id INTEGER PRIMARY KEY,
            channel_id INTEGER
        )
    """)

    # 3. 서버별 자동 부여 역할 설정 테이블
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id INTEGER PRIMARY KEY,
            role_id INTEGER
        )
    """)
    
    conn.commit()
    conn.close()

def save_notice_channel(guild_id: int, channel_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO notice_channels (guild_id, channel_id) VALUES (?, ?)
        ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id
    """, (guild_id, channel_id))
    conn.commit()
    conn.close()

def get_notice_channel(guild_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT channel_id FROM notice_channels WHERE guild_id = ?", (guild_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

def save_guild_role(guild_id: int, role_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO guild_settings (guild_id, role_id) VALUES (?, ?)
        ON CONFLICT(guild_id) DO UPDATE SET role_id=excluded.role_id
    """, (guild_id, role_id))
    conn.commit()
    conn.close()

def get_guild_role(guild_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT role_id FROM guild_settings WHERE guild_id = ?", (guild_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

def save_user_profile(guild_id: int, user_id: int, name: str, twitter: str, gender: str, age: str, memo: str):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO user_profiles (guild_id, user_id, name, twitter, gender, age, memo)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(guild_id, user_id) DO UPDATE SET
            name=excluded.name,
            twitter=excluded.twitter,
            gender=excluded.gender,
            age=excluded.age,
            memo=excluded.memo
    """, (guild_id, user_id, name, twitter, gender, age, memo))
    conn.commit()
    conn.close()

def delete_user_profile(guild_id: int, user_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_profiles WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
    changes = conn.total_changes
    conn.commit()
    conn.close()
    return changes > 0

def get_user_profile(guild_id: int, user_id: int):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT name, twitter, gender, age, memo 
        FROM user_profiles 
        WHERE guild_id = ? AND user_id = ?
    """, (guild_id, user_id))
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

async def send_registration_notice(guild: discord.Guild, user: discord.User, embed: discord.Embed):
    if not guild:
        return  
        
    channel_id = get_notice_channel(guild.id)
    if channel_id:
        channel = guild.get_channel(channel_id)
        if channel:
            await channel.send(content=f"📢 {user.mention} 님이 접수(수정)을/를 완료했습니다!", embed=embed)

async def add_patient_role(guild: discord.Guild, user: discord.User):
    if not guild:
        return

    role_id = get_guild_role(guild.id)
    if not role_id:
        print(f"⚠️ [{guild.name}] 서버에 설정된 역할이 없습니다. (/역할설정 명령어로 먼저 지정해주세요)")
        return

    role = guild.get_role(role_id)
    if role:
        try:
            member = guild.get_member(user.id) or await guild.fetch_member(user.id)
            if member:
                await member.add_roles(role)
                print(f"✅ [{guild.name}] {member.display_name}님에게 '{role.name}' 역할 부여 완료")
        except discord.Forbidden:
            print(f"❌ 권한 오류: [{guild.name}] 봇의 역할 순위가 낮거나 '역할 관리' 권한이 없습니다.")
        except Exception as e:
            print(f"❌ 역할 부여 중 오류 발생: {e}")
    else:
        print(f"⚠️ 경고: [{guild.name}] ID({role_id})에 해당하는 역할을 서버에서 찾을 수 없습니다.")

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


# ==========================================
# [이벤트 파트]
# ==========================================

@bot.event
async def on_ready():
    init_db()
    print(f"로그인 완료: {bot.user.name}")
    try:
        # 글로벌 슬래시 명령어 완전 동기화
        synced = await bot.tree.sync()
        print(f"✅ 총 {len(synced)}개의 슬래시 명령어 동기화 완료.")
    except Exception as e:
        print(f"동기화 에러: {e}")


# ==========================================
# [명령어 파트] (슬래시 & 접두사)
# ==========================================


# 2. 접수
@bot.tree.command(name="접수", description="접수를 합니다")
@app_commands.describe(이름="이름", 트위터="트위터 아이디 (@ 빼고 아이디만 적어주세요)", 성별="성별", 나이="나이", 성향="자신의 성향")
async def register_slash(interaction: discord.Interaction, 이름: str, 트위터: str, 성별: str, 나이: str, 성향: str):
    save_user_profile(interaction.guild.id, interaction.user.id, 이름, 트위터, 성별, 나이, 성향)
    current_data = {"name": 이름, "twitter": 트위터, "gender": 성별, "age": 나이, "memo": 성향}
    embed = create_profile_embed(interaction.user, current_data)
    
    await interaction.response.send_message("✅ 입원 절차가 완료되었습니다. 편하게 대화하며 즐겨주세요.", embed=embed, ephemeral=True)
    await send_registration_notice(interaction.guild, interaction.user, embed)
    await add_patient_role(interaction.guild, interaction.user)

@bot.command(name="접수")
async def register_prefix(ctx, 이름: str, 트위터: str, 성별: str, 나이: str, *, 성향: str):
    save_user_profile(ctx.guild.id, ctx.author.id, 이름, 트위터, 성별, 나이, 성향)
    current_data = {"name": 이름, "twitter": 트위터, "gender": 성별, "age": 나이, "memo": 성향}
    embed = create_profile_embed(ctx.author, current_data)
    
    await ctx.send(content="✅ 입원 절차가 완료되었습니다. 편하게 대화하며 즐겨주세요.", embed=embed)
    await send_registration_notice(ctx.guild, ctx.author, embed)
    await add_patient_role(ctx.guild, ctx.author)

# 3. 검색
@bot.tree.command(name="검색", description="접수한 환자의 프로필을 검색합니다.")
@app_commands.describe(유저="검색할 환자를 선택하거나 멘션하세요")
async def search_slash(interaction: discord.Interaction, 유저: discord.User):
    data = get_user_profile(interaction.guild.id, 유저.id)
    if data:
        embed = create_profile_embed(유저, data)
        await interaction.response.send_message(embed=embed)
    else:
        await interaction.response.send_message("❌ 해당 환자는 이 서버에 접수를 하지 않았습니다.", ephemeral=True)

@bot.command(name="검색")
async def search_prefix(ctx, 유저: discord.User = None):
    target_user = 유저 if 유저 else ctx.author
    data = get_user_profile(ctx.guild.id, target_user.id)
    if data:
        embed = create_profile_embed(target_user, data)
        await ctx.send(embed=embed)
    else:
        await ctx.send(f"❌ {target_user.mention}님은 이 서버에 접수를 하지 않았습니다.")

# 4. 삭제
@bot.tree.command(name="삭제", description="접수한 자신의 개인정보를 접수처에서 삭제합니다.")
async def delete_slash(interaction: discord.Interaction):
    did_delete = delete_user_profile(interaction.guild.id, interaction.user.id)
    if did_delete:
        await interaction.response.send_message("🗑️ 이 서버의 접수 정보가 성공적으로 삭제되었습니다.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ 접수하신 환자 기록이 없습니다.", ephemeral=True)

@bot.command(name="삭제")
async def delete_prefix(ctx):
    did_delete = delete_user_profile(ctx.guild.id, ctx.author.id)
    if did_delete:
        await ctx.send(f"🗑️ {ctx.author.mention}님의 이 서버 접수 정보가 성공적으로 삭제되었습니다.")
    else:
        await ctx.send(f"❌ {ctx.author.mention}님이 접수하신 기록이 없습니다.")

# 5. 역할설정 (✨ 자동 부여 역할 지정)
@bot.tree.command(name="역할설정", description="접수 완료 시 자동 부여할 역할을 지정합니다. (관리자 전용)")
@app_commands.describe(역할="접수 시 유저에게 부여할 역할")
async def set_role_slash(interaction: discord.Interaction, 역할: discord.Role):
    if not interaction.user.guild_permissions.manage_roles:
        await interaction.response.send_message("❌ 이 명령어를 사용할 수 있는 권한(역할 관리)이 없습니다.", ephemeral=True)
        return
    save_guild_role(interaction.guild.id, 역할.id)
    await interaction.response.send_message(f"✅ 접수 완료 시 자동 부여될 역할이 {역할.mention}(으)로 설정되었습니다.", ephemeral=True)

@bot.command(name="역할설정")
@commands.has_permissions(manage_roles=True)
async def set_role_prefix(ctx, 역할: discord.Role):
    save_guild_role(ctx.guild.id, 역할.id)
    await ctx.send(f"✅ 접수 완료 시 자동 부여될 역할이 {역할.mention}(으)로 설정되었습니다.")

# 6. 알림채널설정
@bot.tree.command(name="알림채널설정", description="접수 알림을 받을 채널을 지정합니다. (관리자 권한 필요)")
@app_commands.describe(채널="알림을 받을 채널")
async def set_channel_slash(interaction: discord.Interaction, 채널: discord.TextChannel):
    if not interaction.user.guild_permissions.manage_channels:
        await interaction.response.send_message("❌ 이 명령어를 사용할 수 있는 권한(채널 관리)이 없습니다.", ephemeral=True)
        return
    save_notice_channel(interaction.guild.id, 채널.id)
    await interaction.response.send_message(f"📢 접수 알림 채널이 {채널.mention}(으)로 설정되었습니다.", ephemeral=True)

@bot.command(name="알림채널설정")
@commands.has_permissions(manage_channels=True)
async def set_channel_prefix(ctx, 채널: discord.TextChannel):
    save_notice_channel(ctx.guild.id, 채널.id)
    await ctx.send(f"📢 접수 알림 채널이 {채널.mention}(으)로 설정되었습니다.")

bot.run (token)