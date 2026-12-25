import os
import re
import discord
from discord import app_commands
from discord import PermissionOverwrite as PO
from opentelemetry import trace
from opentelemetry.instrumentation.aiohttp_client import AioHttpClientInstrumentor

SITE = "https://manjamm.vercel.app"
GOLD = discord.Color(0xD4AF37)
OWNER, ADMIN, SUPPORT, CUSTOMER, MEMBER = "👑 المالك", "🛡️ الإدارة", "🎧 الدعم", "💎 زبون", "👤 عضو"

WELCOME = (f"أهلاً فيك بمنجم | MANJAM 💎\nمتجرك للقوالب والكتب الإلكترونية والبرمجيات والأدوات الرقمية.\n"
           f"الموقع: {SITE}\n\nاقرأ القوانين واضغط الزر لتفتحلك القنوات.")
RULES = ("1. الاحترام بين الجميع.\n2. ممنوع السبام والإعلانات والروابط المشبوهة.\n"
         "3. ممنوع نشر أو مشاركة ملفات المنتجات.\n4. مشاكل الطلبات بالتذاكر، مش بالشات العام.\n"
         "5. الإدارة ما بتطلب كلمة سرك أو بيانات بطاقتك أبداً.")

# (اسم القسم، نوع الوصول، القنوات)
LAYOUT = [
    ("📌 معلومات", "public", ["👋・الترحيب", "📜・القوانين"]),
    ("📰 الأخبار", "readonly", ["📢・الإعلانات", "🆕・التحديثات", "🔥・العروض", "🎁・المسابقات"]),
    ("🛒 المتجر", "readonly", ["📦・المنتجات", "🎨・القوالب", "📚・الكتب", "💻・البرمجيات",
                             "🧰・الأدوات", "💳・طرق-الدفع", "🧭・كيف-تشتري"]),
    ("💬 المجتمع", "chat", ["💬・العام", "👤・تعارف", "📸・أعمالكم", "💡・اقتراحات",
                            "⭐・آراء-الزباين", "🤖・الأوامر"]),
    ("💎 الزباين", "vip", ["💎・زباين-vip", "🎟️・خصومات-خاصة"]),
    ("🎫 الدعم", "readonly", ["❓・أسئلة-شائعة", "🎫・افتح-تذكرة"]),
    ("🔒 الإدارة", "staff", ["🔒・الفريق", "📋・الطلبات", "🧾・السجلات"]),
]
VOICE = [("🔊 الصوت", "chat", ["🔊 العام", "🎧 الدعم الصوتي"]),
         ("💎 صوت الزباين", "vip", ["💎 VIP"])]
TICKETS = "📩 التذاكر"

tracer = trace.get_tracer("discordbot")


def traced(name):
    """Root span for one Discord event, so the API calls it makes share a trace."""
    return tracer.start_as_current_span(name, kind=trace.SpanKind.CONSUMER)


def redact_url(url):
    """Keep interaction/webhook tokens and signed CDN query strings out of traces."""
    return re.sub(r"/(interactions|webhooks)/(\d+)/[^/]+", r"/\1/\2/REDACTED", str(url.with_query(None)))


# opentelemetry-instrument already patched aiohttp; patch again to filter URLs.
AioHttpClientInstrumentor().uninstrument()
AioHttpClientInstrumentor().instrument(url_filter=redact_url)


def role(guild, name):
    return discord.utils.get(guild.roles, name=name)


def overwrites(guild, access):
    hidden, read = PO(view_channel=False), PO(view_channel=True, send_messages=False)
    write = PO(view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
    result = {guild.default_role: hidden, guild.me: write}
    if access == "public":
        result[guild.default_role] = read
    elif access == "readonly":
        result[role(guild, MEMBER)] = read
    elif access == "chat":
        result[role(guild, MEMBER)] = write
    elif access == "vip":
        result[role(guild, CUSTOMER)] = write
    for name in (OWNER, ADMIN, SUPPORT):
        result[role(guild, name)] = write
    return result


class Verify(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="موافق على القوانين ✅", style=discord.ButtonStyle.success, custom_id="verify")
    @traced("button verify")
    async def verify(self, interaction, button):
        await interaction.user.add_roles(role(interaction.guild, MEMBER))
        await interaction.response.send_message("تم، أهلاً فيك!", ephemeral=True)
        await log(interaction.guild, f"✅ تحقق: {interaction.user.mention}")


class CloseTicket(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="إغلاق التذكرة 🔒", style=discord.ButtonStyle.danger, custom_id="close")
    @traced("button close")
    async def close(self, interaction, button):
        staff = {role(interaction.guild, n) for n in (OWNER, ADMIN, SUPPORT)}
        if not staff & set(interaction.user.roles):
            return await interaction.response.send_message("الإغلاق للفريق فقط.", ephemeral=True)
        await interaction.response.send_message("جاري الإغلاق...")
        await log(interaction.guild, f"🔒 {interaction.user.mention} سكّر {interaction.channel.name}")
        await interaction.channel.delete()


class OpenTicket(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="افتح تذكرة 🎫", style=discord.ButtonStyle.primary, custom_id="ticket")
    @traced("button open")
    async def open(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        guild, user = interaction.guild, interaction.user
        name = f"ticket-{user.id}"
        channel = discord.utils.get(guild.text_channels, name=name)
        if channel is None:
            perms = overwrites(guild, "staff")
            perms[user] = PO(view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
            category = discord.utils.get(guild.categories, name=TICKETS)
            channel = await guild.create_text_channel(name, category=category, overwrites=perms)
            await channel.send(f"{user.mention} احكيلنا مشكلتك ورقم طلبك. لا تبعت كلمة سر أو بيانات بطاقة.",
                               view=CloseTicket())
            await log(guild, f"🎫 تذكرة جديدة من {user.mention}: {channel.mention}")
        await interaction.followup.send(f"تذكرتك: {channel.mention}", ephemeral=True)


async def build(guild):
    roles = [
        (OWNER, discord.Permissions(administrator=True), GOLD),
        (ADMIN, discord.Permissions(manage_channels=True, manage_messages=True, kick_members=True,
                                    ban_members=True, moderate_members=True), discord.Color.red()),
        (SUPPORT, discord.Permissions(manage_messages=True), discord.Color.blue()),
        (CUSTOMER, discord.Permissions.none(), discord.Color.teal()),
        (MEMBER, discord.Permissions.none(), discord.Color.light_grey()),
    ]
    for name, perms, color in roles:
        if role(guild, name) is None:
            await guild.create_role(name=name, permissions=perms, color=color, hoist=True)

    for category_name, access, channels in LAYOUT + [(TICKETS, "staff", [])]:
        category = discord.utils.get(guild.categories, name=category_name)
        if category is None:
            category = await guild.create_category(category_name, overwrites=overwrites(guild, access))
        for name in channels:
            if discord.utils.get(category.text_channels, name=name) is None:
                channel = await category.create_text_channel(name)
                await post(channel, name)

    for category_name, access, channels in VOICE:
        category = discord.utils.get(guild.categories, name=category_name)
        if category is None:
            perms = overwrites(guild, access)
            for target, value in perms.items():
                if value.view_channel:
                    value.update(connect=True, speak=True)
            category = await guild.create_category(category_name, overwrites=perms)
        for name in channels:
            if discord.utils.get(category.voice_channels, name=name) is None:
                await category.create_voice_channel(name)


async def post(channel, name):
    if "الترحيب" in name:
        await channel.send(embed=discord.Embed(title="💎 منجم | MANJAM", description=WELCOME, color=GOLD))
    elif "القوانين" in name:
        await channel.send(embed=discord.Embed(title="📜 القوانين", description=RULES, color=GOLD), view=Verify())
    elif "تذكرة" in name:
        await channel.send("بدك مساعدة؟ اضغط الزر.", view=OpenTicket())


async def log(guild, text):
    channel = discord.utils.get(guild.text_channels, name="🧾・السجلات")
    if channel:
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())


async def protect(guild):
    await guild.edit(verification_level=discord.VerificationLevel.medium,
                     explicit_content_filter=discord.ContentFilter.all_members,
                     default_notifications=discord.NotificationLevel.only_mentions)
    kind = discord.AutoModRuleTriggerType
    rules = {
        "منع السبام": discord.AutoModTrigger(type=kind.spam),
        "منع كثرة المنشن": discord.AutoModTrigger(type=kind.mention_spam, mention_limit=5),
        "منع دعوات السيرفرات": discord.AutoModTrigger(
            type=kind.keyword, keyword_filter=["*discord.gg/*", "*discord.com/invite/*"]),
    }
    existing = {r.name for r in await guild.fetch_automod_rules()}
    for name, trigger in rules.items():
        if name in existing:
            continue
        try:
            await guild.create_automod_rule(
                name=name, event_type=discord.AutoModRuleEventType.message_send, trigger=trigger,
                actions=[discord.AutoModRuleAction(type=discord.AutoModRuleActionType.block_message)],
                enabled=True, exempt_roles=[role(guild, OWNER), role(guild, ADMIN)])
        except discord.HTTPException as error:
            print(f"تعذرت إضافة قاعدة {name}: {error}")


@app_commands.command(name="product", description="نشر منتج جديد")
@app_commands.default_permissions(administrator=True)
@traced("command /product")
async def product(interaction: discord.Interaction, name: str, price: str, description: str, link: str):
    if not link.startswith("https://"):
        return await interaction.response.send_message("الرابط لازم يبدأ بـ https://", ephemeral=True)
    embed = discord.Embed(title=name, description=description, color=GOLD)
    embed.add_field(name="السعر", value=price)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="شراء 🛒", url=link))
    channel = discord.utils.get(interaction.guild.text_channels, name="📦・المنتجات")
    await channel.send(embed=embed, view=view)
    await interaction.response.send_message("انتشر المنتج ✅", ephemeral=True)


@app_commands.command(name="announce", description="إعلان جديد")
@app_commands.default_permissions(administrator=True)
@traced("command /announce")
async def announce(interaction: discord.Interaction, title: str, text: str):
    channel = discord.utils.get(interaction.guild.text_channels, name="📢・الإعلانات")
    await channel.send(embed=discord.Embed(title=title, description=text, color=GOLD))
    await interaction.response.send_message("انتشر الإعلان ✅", ephemeral=True)


@app_commands.command(name="customer", description="إعطاء رتبة زبون")
@app_commands.default_permissions(administrator=True)
@traced("command /customer")
async def customer(interaction: discord.Interaction, member: discord.Member):
    await member.add_roles(role(interaction.guild, CUSTOMER))
    await log(interaction.guild, f"💎 {member.mention} صار زبون، بواسطة {interaction.user.mention}")
    await interaction.response.send_message("تم ✅", ephemeral=True)


INTRO = {
    "📢・الإعلانات": "هون بتنزل إعلانات منجم الرسمية.",
    "🆕・التحديثات": "تحديثات المنتجات والمتجر.",
    "🔥・العروض": "العروض والخصومات أول بأول.",
    "🎁・المسابقات": "المسابقات بتنعلن هون.",
    "🎨・القوالب": "قسم القوالب.",
    "📚・الكتب": "قسم الكتب الإلكترونية.",
    "💻・البرمجيات": "قسم البرمجيات.",
    "🧰・الأدوات": "قسم الأدوات.",
    "🧭・كيف-تشتري": f"1. اختار منتجك من {SITE}\n2. إذا واجهتك مشكلة افتح تذكرة.",
    "❓・أسئلة-شائعة": "عندك سؤال؟ افتح تذكرة من قناة 🎫・افتح-تذكرة.",
    "⭐・آراء-الزباين": "اشتريت من عنا؟ قيّمنا بأمر /review",
    "💡・اقتراحات": "اكتب اقتراحك، والأعضاء بيصوتوا عليه.",
}


async def fill(guild):
    for name, text in INTRO.items():
        channel = discord.utils.get(guild.text_channels, name=name)
        if channel and not [m async for m in channel.history(limit=1)]:
            await channel.send(embed=discord.Embed(title=name, description=text, color=GOLD))


@app_commands.command(name="post", description="نشر رسالة مرتبة بأي قناة")
@app_commands.default_permissions(administrator=True)
@traced("command /post")
async def post_message(interaction: discord.Interaction, channel: discord.TextChannel, title: str, text: str):
    await channel.send(embed=discord.Embed(title=title, description=text, color=GOLD))
    await interaction.response.send_message("انتشرت ✅", ephemeral=True)


@app_commands.command(name="deliver", description="تسليم ملف لزبون بعد التأكد من الدفع")
@app_commands.default_permissions(administrator=True)
@traced("command /deliver")
async def deliver(interaction: discord.Interaction, member: discord.Member, product_name: str,
                  file: discord.Attachment):
    await interaction.response.defer(ephemeral=True)
    try:
        await member.send(f"شكراً لشرائك من منجم 💎\nمنتجك: {product_name}", file=await file.to_file())
    except discord.HTTPException:
        return await interaction.followup.send("ما وصلت: الخاص مسكر أو الملف كبير.", ephemeral=True)
    await member.add_roles(role(interaction.guild, CUSTOMER))
    orders = discord.utils.get(interaction.guild.text_channels, name="📋・الطلبات")
    await orders.send(f"✅ {member.mention} استلم: {product_name} (بواسطة {interaction.user.mention})",
                      allowed_mentions=discord.AllowedMentions.none())
    await interaction.followup.send("انسلم المنتج ✅", ephemeral=True)


@app_commands.command(name="review", description="قيّم تجربتك")
@app_commands.checks.cooldown(1, 3600)
@traced("command /review")
async def review(interaction: discord.Interaction, stars: app_commands.Range[int, 1, 5], comment: str):
    if role(interaction.guild, CUSTOMER) not in interaction.user.roles:
        return await interaction.response.send_message("التقييم للزباين فقط.", ephemeral=True)
    embed = discord.Embed(title="⭐" * stars, description=comment[:1000], color=GOLD)
    embed.set_author(name=interaction.user.display_name)
    channel = discord.utils.get(interaction.guild.text_channels, name="⭐・آراء-الزباين")
    await channel.send(embed=embed)
    await interaction.response.send_message("شكراً على تقييمك 💎", ephemeral=True)


class Bot(discord.Client):
    @traced("on_member_join")
    async def on_member_join(self, member):
        channel = discord.utils.get(member.guild.text_channels, name="👋・الترحيب")
        rules = discord.utils.get(member.guild.text_channels, name="📜・القوانين")
        if channel and rules:
            await channel.send(f"أهلاً {member.mention} 💎 وافق على القوانين بـ {rules.mention} لتفتحلك القنوات.",
                               delete_after=600)
        await log(member.guild, f"📥 انضم {member.mention}")

    @traced("on_member_remove")
    async def on_member_remove(self, member):
        await log(member.guild, f"📤 غادر {member}")

    async def on_message(self, message):
        if getattr(message.channel, "name", "") == "💡・اقتراحات" and not message.author.bot:
            with traced("on_suggestion"):
                await message.add_reaction("👍")
                await message.add_reaction("👎")

    async def setup_hook(self):
        self.tree = app_commands.CommandTree(self)
        for command in (product, announce, customer, post_message, deliver, review):
            self.tree.add_command(command)
        for view in (Verify(), OpenTicket(), CloseTicket()):
            self.add_view(view)

    @traced("on_ready")
    async def on_ready(self):
        for guild in self.guilds:
            await build(guild)
            await protect(guild)
            await fill(guild)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        print("السيرفر جاهز ✅ خلي البوت شغال عشان الأزرار")


intents = discord.Intents.default()
intents.members = True
Bot(intents=intents).run(os.environ["DISCORD_TOKEN"])
