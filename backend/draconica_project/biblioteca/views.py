import json
import mimetypes
import os
import re
import time
import uuid
import urllib.parse
import urllib.request
from pathlib import Path

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Avg, Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .models import Avaliacao, ForumComentario, ForumTopico, Livro, Usuario

# Diretório base do frontend
BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent.parent
FRONTEND_DIR = PROJECT_ROOT / 'frontend'


# ================= SERVIÇO DE ARQUIVOS ESTÁTICOS / FRONTEND =================

def serve_home(request):
    """Serve a página inicial."""
    caminho = FRONTEND_DIR / 'index' / 'inicial.html'
    if caminho.exists():
        return FileResponse(open(caminho, 'rb'), content_type='text/html')
    return HttpResponse("Página inicial não encontrada.", status=404)


def serve_frontend(request, filename):
    """Serve arquivos HTML, CSS, JS e imagens do projeto com proteção de caminhos."""
    filename = filename.replace('\\', '/').lstrip('/')
    filename = re.sub(r'^(?:\.\./)+', '', filename)

    # 1. Procura na pasta frontend/index (arquivos HTML principais)
    caminho_index = FRONTEND_DIR / 'index' / filename
    if caminho_index.is_file():
        content_type, _ = mimetypes.guess_type(str(caminho_index))
        return FileResponse(open(caminho_index, 'rb'), content_type=content_type or 'text/html')

    # 2. Suporte para rota /media/ mapeada para frontend/uploads/
    if filename.startswith('media/'):
        caminho_media = FRONTEND_DIR / 'uploads' / filename[6:]
        if caminho_media.is_file():
            content_type, _ = mimetypes.guess_type(str(caminho_media))
            return FileResponse(open(caminho_media, 'rb'), content_type=content_type or 'application/octet-stream')

    # 3. Procura em toda a pasta frontend (incluindo static, css, js, imagens, uploads)
    caminho_geral = FRONTEND_DIR / filename
    if caminho_geral.is_file():
        content_type, _ = mimetypes.guess_type(str(caminho_geral))
        return FileResponse(open(caminho_geral, 'rb'), content_type=content_type or 'application/octet-stream')

    return JsonResponse({"erro": "Arquivo não encontrado", "caminho": filename}, status=404)


# ================= ROTAS DE AUTENTICAÇÃO =================

def enviar_email_local(assunto, corpo, destinatario):
    """Envia e-mail via SMTP do Gmail configurado por variáveis de ambiente."""
    if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
        return False, "Credenciais de e-mail não configuradas no ambiente."
    try:
        send_mail(
            assunto,
            corpo,
            settings.DEFAULT_FROM_EMAIL,
            [destinatario],
            fail_silently=False,
        )
        return True, None
    except Exception as e:
        return False, str(e)


def validar_complexidade_senha(senha):
    """Valida os requisitos de senha: mín 8 caracteres, número, especial, maiúscula e minúscula."""
    if len(senha) < 8:
        return False, "A senha deve conter no mínimo 8 caracteres."
    if not re.search(r'[0-9]', senha):
        return False, "A senha deve conter pelo menos um número."
    if not re.search(r'[A-Z]', senha):
        return False, "A senha deve conter pelo menos uma letra maiúscula."
    if not re.search(r'[a-z]', senha):
        return False, "A senha deve conter pelo menos uma letra minúscula."
    if not re.search(r'[^a-zA-Z0-9]', senha):
        return False, "A senha deve conter pelo menos um caractere especial (!@#$%^&* etc)."
    return True, ""

@csrf_exempt
def auth_register(request):
    """Registra uma nova conta de aventureiro."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    nome = dados.get('nome', '').strip()
    email = dados.get('email', '').strip().lower()
    senha = dados.get('senha', '').strip()
    confirmar_senha = dados.get('confirmar_senha')
    avatar = dados.get('avatar') or '/imagens/avatar-padrao.svg'

    if not nome or not email or not senha:
        return JsonResponse({"erro": "Preencha todos os campos obrigatórios (nome, email e senha)."}, status=400)

    if confirmar_senha is not None and senha != confirmar_senha.strip():
        return JsonResponse({"erro": "A senha e a confirmação de senha não coincidem."}, status=400)

    valida, msg_erro = validar_complexidade_senha(senha)
    if not valida:
        return JsonResponse({"erro": msg_erro}, status=400)

    if Usuario.objects.filter(email=email).exists():
        return JsonResponse({"erro": "Este email já está cadastrado na guilda."}, status=409)

    email_token = uuid.uuid4().hex
    usuario = Usuario(
        nome=nome,
        email=email,
        avatar=avatar,
        bio='',
        status_jogo='procurando_campanha',
        email_confirmado=False,
        email_token=email_token
    )
    usuario.set_senha(senha)
    usuario.save()

    link_confirmacao = request.build_absolute_uri(
        f"/login.html?confirmar_token={email_token}&email={urllib.parse.quote(email)}"
    )
    email_enviado, _ = enviar_email_local(
        "Confirme seu e-mail - Biblioteca Dracônica",
        f"Saudações, {nome}!\n\nConfirme seu e-mail clicando no link abaixo:\n{link_confirmacao}\n\nSe não foi você, ignore esta mensagem.",
        email,
    )

    return JsonResponse({
        "mensagem": "Cadastro realizado com sucesso! Bem-vindo à guilda.",
        "email_enviado": email_enviado,
        "usuario": usuario.to_dict()
    }, status=201)


@csrf_exempt
def auth_login(request):
    """Autentica o aventureiro no sistema."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    email = dados.get('email', '').strip().lower()
    senha = dados.get('senha', '').strip()

    if not email or not senha:
        return JsonResponse({"erro": "Email e senha são obrigatórios."}, status=400)

    usuario = Usuario.objects.filter(email=email).first()
    if not usuario or not usuario.check_senha(senha):
        return JsonResponse({"erro": "Email ou Senha incorreto"}, status=401)

    return JsonResponse({
        "mensagem": f"Saudações, {usuario.nome}! Login realizado com sucesso.",
        "usuario": usuario.to_dict()
    }, status=200)



@csrf_exempt
def auth_recuperar_senha(request):
    """Envia o link / token de confirmação de recuperação de senha."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)
    
    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    email = dados.get('email', '').strip().lower()
    if not email:
        return JsonResponse({"erro": "Email é obrigatório."}, status=400)

    usuario = Usuario.objects.filter(email=email).first()
    if not usuario:
        return JsonResponse({"erro": "Email não encontrado na guilda."}, status=404)

    token = uuid.uuid4().hex[:12]
    usuario.reset_token = token
    usuario.save(update_fields=['reset_token'])

    link_recuperacao = request.build_absolute_uri(
        f"/recuperar-senha.html?token={token}&email={urllib.parse.quote(usuario.email)}"
    )
    email_enviado, _ = enviar_email_local(
        "Recuperação de senha - Biblioteca Dracônica",
        f"Olá, {usuario.nome}!\n\nPara criar uma nova senha, acesse o link abaixo:\n{link_recuperacao}\n\nSe não solicitou a troca, ignore esta mensagem.",
        usuario.email,
    )

    return JsonResponse({
        "mensagem": "Enviamos um link de recuperação para o seu e-mail." if email_enviado else "Solicitação registrada. Configure o envio de e-mail para receber o link na caixa de entrada.",
        "email_enviado": email_enviado,
        "email": usuario.email,
    }, status=200)


@csrf_exempt
def auth_confirmar_email(request):
    """Confirma o e-mail de um aventureiro pelo token enviado no cadastro."""
    if request.method == 'GET':
        email = request.GET.get('email', '').strip().lower()
        token = request.GET.get('token', '').strip()
    elif request.method == 'POST':
        try:
            dados = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            dados = {}
        email = dados.get('email', '').strip().lower()
        token = dados.get('token', '').strip()
    else:
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    if not email or not token:
        return JsonResponse({"erro": "Link de confirmação inválido."}, status=400)

    usuario = Usuario.objects.filter(email=email, email_token=token).first()
    if not usuario:
        return JsonResponse({"erro": "Link de confirmação inválido ou já utilizado."}, status=400)

    usuario.email_confirmado = True
    usuario.email_token = ''
    usuario.save(update_fields=['email_confirmado', 'email_token'])
    return JsonResponse({"mensagem": "E-mail confirmado com sucesso!"}, status=200)


@csrf_exempt
def auth_redefinir_senha(request):
    """Muda a senha da conta do usuário após confirmação."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    email = dados.get('email', '').strip().lower()
    nova_senha = dados.get('nova_senha', '').strip()
    confirmar_senha = dados.get('confirmar_senha', '').strip()
    token = dados.get('token', '').strip()

    if not email or not nova_senha or not confirmar_senha:
        return JsonResponse({"erro": "Preencha todos os campos (email, nova senha e confirmação)."}, status=400)

    if nova_senha != confirmar_senha:
        return JsonResponse({"erro": "A nova senha e a confirmação não coincidem."}, status=400)

    valida, msg_erro = validar_complexidade_senha(nova_senha)
    if not valida:
        return JsonResponse({"erro": msg_erro}, status=400)

    usuario = Usuario.objects.filter(email=email).first()
    if not usuario:
        return JsonResponse({"erro": "Email não cadastrado."}, status=404)

    if token and usuario.reset_token and usuario.reset_token != token:
        return JsonResponse({"erro": "Token de recuperação inválido ou expirado."}, status=400)

    usuario.set_senha(nova_senha)
    usuario.reset_token = ''
    usuario.save()

    return JsonResponse({
        "mensagem": "Senha alterada com sucesso! Você já pode entrar com sua nova senha.",
        "email": usuario.email
    }, status=200)

# ================= ROTAS DE PERFIL DE USUÁRIO =================

@csrf_exempt
def usuarios_perfil(request, user_id=None):
    """Obtém ou atualiza os dados do perfil do aventureiro."""
    if request.method == 'GET':
        if not user_id:
            user_id = request.GET.get('id')
        email = request.GET.get('email', '').strip().lower()
        nome = request.GET.get('nome', '').strip()

        usuario = None
        if user_id:
            usuario = Usuario.objects.filter(id=user_id).first()
        elif email:
            usuario = Usuario.objects.filter(email=email).first()
        elif nome:
            usuario = Usuario.objects.filter(nome__iexact=nome).first()
            if not usuario:
                usuario = Usuario.objects.filter(nome__icontains=nome).first()

        if not usuario:
            return JsonResponse({"erro": "Aventureiro não encontrado."}, status=404)

        return JsonResponse(usuario.to_dict())

    elif request.method == 'PUT':
        try:
            dados = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            dados = {}

        uid = dados.get('id') or user_id
        if not uid:
            return JsonResponse({"erro": "ID do usuário é obrigatório."}, status=400)

        usuario = Usuario.objects.filter(id=uid).first()
        if not usuario:
            return JsonResponse({"erro": "Aventureiro não encontrado."}, status=404)

        if 'nome' in dados and dados['nome'].strip():
            usuario.nome = dados['nome'].strip()
        if 'bio' in dados:
            usuario.bio = dados['bio'].strip()
        if 'status_jogo' in dados and dados['status_jogo'] in ['procurando_campanha', 'procurando_jogadores', 'em_campanha']:
            usuario.status_jogo = dados['status_jogo']
        if 'avatar' in dados and dados['avatar']:
            usuario.avatar = dados['avatar']
        if 'banner' in dados and dados['banner']:
            usuario.banner = dados['banner']

        usuario.save()

        return JsonResponse({
            "mensagem": "Perfil do aventureiro atualizado com sucesso!",
            "usuario": usuario.to_dict()
        })

    return JsonResponse({"erro": "Método não permitido"}, status=405)


def _salvar_imagem_usuario(request, subpasta, campo):
    """Helper compartilhado para upload de avatar ou banner do usuário."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    uid = request.POST.get('usuario_id') or request.POST.get('id')
    email = (request.POST.get('email') or '').strip().lower()
    usuario = None
    if uid and str(uid).isdigit():
        usuario = Usuario.objects.filter(id=int(uid)).first()
    if not usuario and email:
        usuario = Usuario.objects.filter(email=email).first()

    if not usuario:
        return JsonResponse({"erro": "Aventureiro não encontrado."}, status=404)

    arquivo = request.FILES.get('arquivo') or request.FILES.get(campo)
    if not arquivo:
        return JsonResponse({"erro": "Nenhuma imagem enviada."}, status=400)

    nome_limpo = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', arquivo.name)
    nome_final = f"{campo}_{usuario.id}_{int(time.time())}_{nome_limpo}"
    destino = FRONTEND_DIR / 'uploads' / subpasta / nome_final
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, 'wb+') as f:
        for chunk in arquivo.chunks():
            f.write(chunk)

    url_relativa = f"/uploads/{subpasta}/{nome_final}"
    setattr(usuario, campo, url_relativa)
    usuario.save(update_fields=[campo])

    return JsonResponse({
        "mensagem": f"{campo.capitalize()} atualizado com sucesso!",
        campo: url_relativa,
        "usuario": usuario.to_dict()
    }, status=200)


@csrf_exempt
def usuarios_avatar(request):
    """Faz upload da imagem de avatar do usuário."""
    return _salvar_imagem_usuario(request, 'avatars', 'avatar')


@csrf_exempt
def usuarios_banner(request):
    """Faz upload da imagem de banner do perfil do usuário."""
    return _salvar_imagem_usuario(request, 'banners', 'banner')


def usuarios_atividades(request):
    """Retorna as atividades sociais do aventureiro: tópicos criados, respondidos e avaliações."""
    nome = request.GET.get('nome', '').strip()
    if not nome:
        return JsonResponse({"erro": "Parâmetro nome é obrigatório."}, status=400)

    # 1. Tópicos criados pelo usuário
    topicos_criados_qs = ForumTopico.objects.filter(autor=nome).order_by('-data_criacao')
    topicos_criados = [t.to_dict() for t in topicos_criados_qs]

    # 2. Tópicos onde o usuário comentou/respondeu (excluindo os que ele mesmo criou)
    respondidos_ids = ForumComentario.objects.filter(usuario=nome).exclude(topico__autor=nome).values_list('topico_id', flat=True).distinct()
    topicos_respondidos_qs = ForumTopico.objects.filter(id__in=respondidos_ids).order_by('-data_criacao')
    topicos_respondidos = [t.to_dict() for t in topicos_respondidos_qs]

    # 3. Avaliações feitas pelo usuário
    avaliacoes_qs = Avaliacao.objects.filter(usuario=nome).select_related('livro').order_by('-data_criacao')
    avaliacoes = []
    for a in avaliacoes_qs:
        item = a.to_dict()
        item['livro_titulo'] = a.livro.titulo
        item['livro_capa'] = a.livro.capa_url
        item['livro_sistema'] = a.livro.sistema
        avaliacoes.append(item)

    return JsonResponse({
        "usuario": nome,
        "topicos_criados": topicos_criados,
        "topicos_respondidos": topicos_respondidos,
        "avaliacoes": avaliacoes
    })


def usuarios_list(request):
    """Lista todos os aventureiros da guilda."""
    busca = request.GET.get('busca', '').strip()
    qs = Usuario.objects.all().order_by('nome')
    if busca:
        qs = qs.filter(Q(nome__icontains=busca) | Q(bio__icontains=busca))
    return JsonResponse([u.to_dict() for u in qs], safe=False)


# ================= ROTAS DE LIVROS & GRIMÓRIOS =================

def _baixar_imagem_capa(url, prefixo):
    """Baixa a imagem da URL e salva localmente em frontend/imagens/capas/."""
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            ctype = (resp.headers.get('Content-Type') or '').lower()
            data = resp.read()
            if len(data) < 1000 or ('image' not in ctype and not url.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))):
                return ''
            ext = 'jpg'
            if 'png' in ctype or '.png' in url.lower():
                ext = 'png'
            elif 'webp' in ctype or '.webp' in url.lower():
                ext = 'webp'
            nome = f"capa_{prefixo}.{ext}"
            destino = FRONTEND_DIR / 'imagens' / 'capas' / nome
            destino.parent.mkdir(parents=True, exist_ok=True)
            with open(destino, 'wb') as f:
                f.write(data)
            return f"/imagens/capas/{nome}"
    except Exception:
        return ''


import unicodedata


def _normalizar_texto(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9\s]', ' ', s)


_STOPWORDS = {'the', 'and', 'for', 'with', 'from', 'dos', 'das', 'para', 'com', 'uma', 'por', 'rpg', 'edicao', 'edition', 'livro', 'book', 'guia', 'guide', 'manual', 'basico', 'core', 'rulebook', 'vol'}
_TERMOS_IMPROPRIOS = {'erotica', 'erotic', 'adult', 'porn', 'pornography', 'hentai', 'xxx', 'fetish', 'bdsm', 'nudity', 'nsfw', 'sexuality'}


def _palavras_chave(texto):
    return [w for w in _normalizar_texto(texto).split() if len(w) >= 3 and w not in _STOPWORDS]


def _resultado_bate(t_busca, a_busca, res_titulo, res_autores, subjects=None, maturity=None):
    """Confere se título e autor batem e descarta qualquer resultado impróprio."""
    if maturity and str(maturity).upper() == 'MATURE':
        return False
    if subjects:
        subj_txt = _normalizar_texto(' '.join(str(s) for s in subjects))
        if any(bad in subj_txt.split() for bad in _TERMOS_IMPROPRIOS):
            return False
    res_norm = _normalizar_texto(res_titulo)
    if any(bad in res_norm.split() for bad in _TERMOS_IMPROPRIOS):
        return False

    palavras_busca = _palavras_chave(t_busca)
    if not palavras_busca:
        return False
    palavras_res = set(_normalizar_texto(res_titulo).split())
    acertos = sum(1 for w in palavras_busca if w in palavras_res)
    taxa_titulo = acertos / len(palavras_busca)
    if len(palavras_busca) >= 2 and acertos < 2:
        return False
    if taxa_titulo < 0.6:
        return False

    autor_curto = (a_busca or '').split('(')[0].split('/')[0].strip()
    palavras_autor = [w for w in _palavras_chave(autor_curto) if w not in {'games', 'editora', 'press', 'studio', 'publications'}]
    if palavras_autor and res_autores:
        autores_norm = _normalizar_texto(' '.join(res_autores))
        autor_bate = any(w in autores_norm for w in palavras_autor)
        if not autor_bate and taxa_titulo < 0.85:
            return False

    return True


_ISBN_CONHECIDOS = {
    'd&d 5e - livro do jogador': '9780786965601',
    'd&d 5e - guia do mestre': '9780786965625',
    'd&d 5e - manual dos monstros': '9780786965618',
    'd&d 5e - caldeirão de tasha para tudo': '9780786967025',
    'd&d 5e - guia de xanathar para todas as coisas': '9780786966110',
    'd&d 5e - tesouro dos dragões de fizban': '9780786967292',
    'pathfinder 2ª edição - livro básico': '9781640781689',
    'chamado de cthulhu 7ª edição': '9781568824307',
    'pulp cthulhu - suplemento 7e': '9781568824222',
    'vampiro: a máscara 5ª edição (v5)': '9781912200924',
    'kult: divindade perdida': '9789188805010',
    "delta green: agent's handbook": '9781940410210',
    'alien rpg - livro de regras': '9789188805553',
    'starfinder - livro básico': '9781601259561',
    'cyberpunk red': '9781950911066',
    'ryuutama: natural fantasy rpg': '9780990531500',
    'tenra bansho zero': '9780988781504',
    'anima: beyond fantasy': '9781589944626',
    'fabula ultima - livro básico': '9788894572490',
}

_TRADUCOES_TITULO = [
    ('d&d 5e - livro do jogador', "Player's Handbook Dungeons & Dragons 5th Edition"),
    ('d&d 5e - guia do mestre', "Dungeon Master's Guide Dungeons & Dragons 5th Edition"),
    ('d&d 5e - manual dos monstros', 'Monster Manual Dungeons & Dragons 5th Edition'),
    ('d&d 5e - caldeirão de tasha para tudo', "Tasha's Cauldron of Everything"),
    ('d&d 5e - guia de xanathar para todas as coisas', "Xanathar's Guide to Everything"),
    ('d&d 5e - tesouro dos dragões de fizban', "Fizban's Treasury of Dragons"),
    ('fabula ultima - livro básico', 'Fabula Ultima Core Rulebook'),
    ('fabula ultima - guia do mestre', 'Fabula Ultima Game Master Toolkit'),
    ('atlas techno fantasy - fabula ultima', 'Fabula Ultima Atlas Techno Fantasy'),
    ('atlas high fantasy - fabula ultima', 'Fabula Ultima Atlas High Fantasy'),
    ('atlas natural fantasy - fabula ultima', 'Fabula Ultima Atlas Natural Fantasy'),
    ('chamado de cthulhu 7ª edição', 'Call of Cthulhu Keeper Rulebook 7th Edition'),
    ('pulp cthulhu - suplemento 7e', 'Pulp Cthulhu'),
    ('vampiro: a máscara 5ª edição', 'Vampire: The Masquerade 5th Edition'),
    ('kult: divindade perdida', 'Kult: Divinity Lost'),
    ('pathfinder 2ª edição - livro básico', 'Pathfinder Core Rulebook 2nd Edition'),
    ('alien rpg - livro de regras', 'Alien RPG Core Rulebook'),
    ('starfinder - livro básico', 'Starfinder Core Rulebook'),
]

_DOMINIOS_OFICIAIS = (
    'dnd.wizards.com', 'jamboeditora.com.br', 'newordereditora.com', 'galapagosjogos.com.br',
    'mundogalapagos.com.br', 'devir.com.br', 'needgames.it', 'kotohi.com', 'edge-studio.net',
    'koboldpress.com', 'talsorianstore.com', 'drivethrurpg.com', 'amazon.com.br', 'amazon.com',
    'paizo.com', 'chaosium.com', 'freeleaguepublishing.com', 'thearcanelibrary.com',
    'ghostfiregaming.com', 'catarse.me', 'kickstarter.com', 'bookwalker.jp',
    'saraiva.com.br', 'goodreads.com', 'skoob.com.br',
)


def _edicao_bate(titulo_orig, res_titulo):
    """Garante que não pegamos edição errada ou outro sistema (ex: Pathfinder no lugar de D&D)."""
    t_orig = (titulo_orig or '').lower()
    t_res = (res_titulo or '').lower()
    if 'd&d' in t_orig or 'dungeons' in t_orig:
        if any(bad in t_res for bad in ('pathfinder', 'planescape', 'guia do plano', '1st edition', '2nd edition', '3rd edition', '3.5', '4th edition', 'advanced dungeons')):
            return False
    if '2ª edição' in t_orig or '2e' in t_orig:
        if '1st edition' in t_res:
            return False
    return True


def _buscar_wikipedia_capa(titulo_busca, autor_busca=''):
    """Busca imagem da infobox do livro na Wikipedia (EN e PT)."""
    q = urllib.parse.quote_plus(titulo_busca)
    for lang in ('en', 'pt'):
        try:
            search_url = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}&srlimit=3&format=json"
            req = urllib.request.Request(search_url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                for item in (data.get('query', {}).get('search') or []):
                    page_title = item.get('title', '')
                    if not _resultado_bate(titulo_busca, autor_busca, page_title, []):
                        continue
                    if not _edicao_bate(titulo_busca, page_title):
                        continue
                    img_url = f"https://{lang}.wikipedia.org/w/api.php?action=query&titles={urllib.parse.quote_plus(page_title)}&prop=pageimages&pithumbsize=600&format=json"
                    req2 = urllib.request.Request(img_url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
                    with urllib.request.urlopen(req2, timeout=4) as resp2:
                        d2 = json.loads(resp2.read().decode('utf-8'))
                        pages = d2.get('query', {}).get('pages', {})
                        for p in pages.values():
                            src = p.get('thumbnail', {}).get('source')
                            if src and not src.lower().endswith('.svg'):
                                return src
        except Exception:
            pass
    return ''


def _buscar_pagina_oficial_capa(url_pagina, titulo_orig):
    """Extrai og:image/twitter:image de página oficial de editora, loja ou DriveThruRPG, confirmando o título."""
    if not url_pagina or not url_pagina.startswith('http'):
        return ''
    host = urllib.parse.urlparse(url_pagina).netloc.lower()
    if not any(d in host for d in _DOMINIOS_OFICIAIS):
        return ''
    try:
        req = urllib.request.Request(url_pagina, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept-Language': 'pt-BR,pt;q=0.9,en;q=0.8'
        })
        with urllib.request.urlopen(req, timeout=6) as resp:
            html = resp.read(250000).decode('utf-8', errors='ignore')
            title_m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
            og_title_m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html, re.I)
            page_title = (og_title_m.group(1) if og_title_m else (title_m.group(1) if title_m else '')).strip()
            palavras = _palavras_chave(titulo_orig)
            if not page_title or not palavras:
                return ''
            norm_page = _normalizar_texto(page_title)
            if not any(w in norm_page for w in palavras):
                return ''
            for pat in [
                r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
                r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
            ]:
                m = re.search(pat, html, re.I)
                if m:
                    img = urllib.parse.urljoin(url_pagina, m.group(1).strip())
                    if any(bad in img.lower() for bad in ('logo', 'favicon', 'avatar', 'default', 'placeholder')):
                        continue
                    return img
    except Exception:
        pass
    return ''


def _buscar_isbn_capa(isbn, titulo_orig=''):
    """Busca capa por ISBN na Open Library e Google Books, validando título."""
    if not isbn:
        return ''
    try:
        ol_isbn = f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn}&format=json&jscmd=data"
        req = urllib.request.Request(ol_isbn, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            info = data.get(f"ISBN:{isbn}", {})
            cover = info.get('cover', {})
            res_t = info.get('title', '')
            if (cover.get('large') or cover.get('medium')) and _edicao_bate(titulo_orig, res_t):
                return cover.get('large') or cover.get('medium')
    except Exception:
        pass
    try:
        gb_url = f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}&maxResults=1"
        req = urllib.request.Request(gb_url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            for item in (data.get('items') or []):
                vi = item.get('volumeInfo', {})
                links = vi.get('imageLinks', {})
                thumb = links.get('thumbnail') or links.get('smallThumbnail')
                if thumb and str(vi.get('maturityRating', '')).upper() != 'MATURE' and _edicao_bate(titulo_orig, vi.get('title', '')):
                    return thumb.replace('http://', 'https://')
    except Exception:
        pass
    return ''


def _buscar_goodreads_capa(titulo_busca, titulo_orig=''):
    """Busca capa no Goodreads confirmando título do livro."""
    try:
        q = urllib.parse.quote_plus(titulo_busca)
        url = f"https://www.goodreads.com/search?q={q}"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read(200000).decode('utf-8', errors='ignore')
            # Procura primeiro link de livro que bata com as palavras do título
            for m in re.finditer(r'<a[^>]+class="bookTitle"[^>]+href="([^"]+)"[^>]*>.*?<span[^>]*>(.*?)</span>', html, re.S):
                href, btitle = m.group(1), re.sub(r'<[^>]+>', '', m.group(2)).strip()
                if _edicao_bate(titulo_orig or titulo_busca, btitle) and _resultado_bate(titulo_busca, '', btitle, []):
                    book_url = urllib.parse.urljoin('https://www.goodreads.com', href)
                    return _buscar_pagina_oficial_capa(book_url, titulo_busca)
    except Exception:
        pass
    return ''


def _consultar_url_capa_publica(titulo, autor='', link_compra=''):
    """Busca URL de capa real na ordem: Open Library, Google Books, Wikipedia/Wikimedia, site oficial/loja/DriveThruRPG/Goodreads."""
    # 0. Busca por ISBN (do link_compra ou tabela conhecida de RPGs)
    isbn_match = re.search(r'(?:/dp/|isbn[=:])([0-9]{9}[0-9X]|[0-9]{13})', link_compra or '', re.I)
    isbn = isbn_match.group(1) if isbn_match else _ISBN_CONHECIDOS.get((titulo or '').lower(), '')
    if isbn:
        capa_isbn = _buscar_isbn_capa(isbn, titulo)
        if capa_isbn:
            return capa_isbn

    candidatos = [(titulo, autor)]
    t_lower = (titulo or '').lower()
    for pt, en in _TRADUCOES_TITULO:
        if pt in t_lower:
            candidatos.insert(0, (en, autor))

    limpar = lambda s: re.sub(r'\s+', ' ', re.sub(r'^(D&D\s*5E\s*-\s*|Ordem Paranormal\s*-\s*)', '', s or '', flags=re.I)).strip()
    t_limpo = limpar(titulo)
    if t_limpo and t_limpo != titulo:
        candidatos.append((t_limpo, autor))

    # 1. Open Library
    for t_busca, a_busca in candidatos:
        q_title = urllib.parse.quote_plus(t_busca)
        autor_curto = (a_busca or '').split('(')[0].split('/')[0].strip()
        q_author = urllib.parse.quote_plus(autor_curto)
        for ol_url in [
            f"https://openlibrary.org/search.json?title={q_title}" + (f"&author={q_author}" if q_author else "") + "&limit=5",
            f"https://openlibrary.org/search.json?title={q_title}&limit=5",
        ]:
            try:
                req = urllib.request.Request(ol_url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    for doc in (data.get('docs') or []):
                        res_t = doc.get('title', '')
                        if doc.get('cover_i') and _edicao_bate(titulo, res_t) and _resultado_bate(
                            t_busca, a_busca, res_t, doc.get('author_name', []), subjects=doc.get('subject', [])
                        ):
                            return f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg"
            except Exception:
                pass

    # 2. Google Books
    for t_busca, a_busca in candidatos:
        autor_curto = (a_busca or '').split('(')[0].split('/')[0].strip()
        for gb_q in [
            f"intitle:{t_busca}" + (f"+inauthor:{autor_curto}" if autor_curto else ""),
            f"intitle:{t_busca}",
        ]:
            try:
                gb_url = f"https://www.googleapis.com/books/v1/volumes?q={urllib.parse.quote_plus(gb_q)}&maxResults=5"
                req = urllib.request.Request(gb_url, headers={'User-Agent': 'BibliotecaDraconica/1.0'})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    for item in (data.get('items') or []):
                        vi = item.get('volumeInfo', {})
                        res_t = vi.get('title', '')
                        links = vi.get('imageLinks', {})
                        thumb = links.get('thumbnail') or links.get('smallThumbnail')
                        if thumb and _edicao_bate(titulo, res_t) and _resultado_bate(
                            t_busca, a_busca, res_t, vi.get('authors', []),
                            subjects=vi.get('categories', []), maturity=vi.get('maturityRating')
                        ):
                            return thumb.replace('http://', 'https://')
            except Exception:
                pass

    # 3. Wikipedia / Wikimedia Commons
    for t_busca, a_busca in candidatos:
        wiki_img = _buscar_wikipedia_capa(t_busca, a_busca)
        if wiki_img:
            return wiki_img

    # 4. Site oficial da editora / loja / DriveThruRPG
    if link_compra:
        oficial_img = _buscar_pagina_oficial_capa(link_compra, titulo)
        if oficial_img:
            return oficial_img

    # 5. Goodreads (com validação estrita de título)
    for t_busca, _ in candidatos[:2]:
        gr_img = _buscar_goodreads_capa(t_busca, titulo)
        if gr_img:
            return gr_img

    return ''


def buscar_e_baixar_capa_publica(titulo, autor='', prefixo=None, link_compra=''):
    """Busca capa real validada e salva localmente em frontend/imagens/capas/."""
    url = _consultar_url_capa_publica(titulo, autor, link_compra=link_compra)
    if not url:
        return ''
    return _baixar_imagem_capa(url, prefixo or int(time.time()))


@csrf_exempt
def livros_list(request):
    """Lista ou adiciona grimórios no acervo da biblioteca."""
    if request.method == 'GET':
        busca = request.GET.get('busca', '').strip()
        sistema = request.GET.get('sistema', '').strip()
        tipo_jogo = request.GET.get('tipo_jogo', '').strip()
        tipo_link = request.GET.get('tipo_link', '').strip()
        categoria = request.GET.get('categoria', '').strip()
        status_aprovacao = request.GET.get('status_aprovacao', 'aprovado')

        if status_aprovacao == 'todos':
            qs = Livro.objects.select_related('usuario_submissao').all()
        elif status_aprovacao:
            qs = Livro.objects.select_related('usuario_submissao').filter(status_aprovacao=status_aprovacao)
        else:
            qs = Livro.objects.select_related('usuario_submissao').filter(status_aprovacao='aprovado')

        if request.GET.get('incluir_ocultos') != '1':
            qs = qs.filter(oculto=False)

        if busca:
            qs = qs.filter(
                Q(titulo__icontains=busca) |
                Q(autor__icontains=busca) |
                Q(sistema__icontains=busca) |
                Q(sinopse__icontains=busca) |
                Q(tags__icontains=busca) |
                Q(tipo_jogo__icontains=busca)
            )

        if sistema and sistema != 'Todos':
            qs = qs.filter(sistema__iexact=sistema)

        if tipo_jogo and tipo_jogo != 'Todos':
            qs = qs.filter(tipo_jogo__iexact=tipo_jogo)

        if tipo_link and tipo_link != 'Todos':
            qs = qs.filter(tipo_link=tipo_link)

        if categoria and categoria != 'Todos':
            qs = qs.filter(categoria__iexact=categoria)

        qs = qs.annotate(
            media_avaliacao=Avg('avaliacoes__nota'),
            total_avaliacoes=Count('avaliacoes')
        ).order_by('id')

        page = request.GET.get('page')
        page_size = request.GET.get('page_size')
        if page and str(page).isdigit():
            p = max(1, int(page))
            ps = max(1, min(100, int(page_size))) if (page_size and str(page_size).isdigit()) else 24
            qs = qs[(p - 1) * ps: p * ps]

        resultado = []
        for l in qs:
            d = l.to_dict()
            d['media_avaliacao'] = round(l.media_avaliacao, 1) if l.media_avaliacao else 5.0
            d['total_avaliacoes'] = l.total_avaliacoes
            resultado.append(d)

        return JsonResponse(resultado, safe=False)

    elif request.method == 'POST':
        # Permite criação direta via API (usado em testes ou por administradores)
        try:
            dados = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            dados = {}

        titulo = dados.get('titulo', '').strip()
        autor = dados.get('autor', '').strip()
        sistema = dados.get('sistema', '').strip()
        tipo_jogo = dados.get('tipo_jogo', 'Fantasia Medieval').strip()
        categoria = dados.get('categoria', 'Manual Principal').strip()
        sinopse = dados.get('sinopse', '').strip() or dados.get('descricao', '').strip()
        tags = dados.get('tags', '').strip()
        capa_url = dados.get('capa_url', '').strip()
        link_compra = dados.get('link_compra')
        tipo_link = dados.get('tipo_link')
        status_aprovacao = dados.get('status_aprovacao', 'aprovado')

        if not titulo or not autor or not sistema:
            return JsonResponse({"erro": "Título, autor e sistema são obrigatórios."}, status=400)

        if not capa_url:
            capa_url = buscar_e_baixar_capa_publica(titulo, autor, link_compra=link_compra or '')

        livro = Livro.objects.create(
            titulo=titulo,
            autor=autor,
            sistema=sistema,
            tipo_jogo=tipo_jogo,
            categoria=categoria,
            sinopse=sinopse,
            tags=tags,
            capa_url=capa_url,
            link_compra=link_compra,
            tipo_link=tipo_link,
            status_aprovacao=status_aprovacao,
            oculto=(not bool(capa_url))
        )

        return JsonResponse({
            "mensagem": "Livro cadastrado com sucesso!",
            "id": livro.id,
            "livro": livro.to_dict()
        }, status=201)

    return JsonResponse({"erro": "Método não permitido"}, status=405)


def livro_detail(request, livro_id):
    """Retorna detalhes de um grimório específico e suas avaliações."""
    livro = Livro.objects.filter(id=livro_id).first()
    if not livro:
        return JsonResponse({"erro": "Grimório não encontrado."}, status=404)
    return JsonResponse(livro.to_dict(include_avaliacoes=True))


@csrf_exempt
def livro_avaliar(request, livro_id):
    """Envia uma avaliação de 1 a 5 estrelas para um grimório."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    livro = Livro.objects.filter(id=livro_id).first()
    if not livro:
        return JsonResponse({"erro": "Grimório não encontrado."}, status=404)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    usuario = dados.get('usuario', 'Aventureiro Anônimo').strip() or 'Aventureiro Anônimo'
    try:
        nota = int(dados.get('nota', 5))
    except (ValueError, TypeError):
        nota = 5
    nota = max(1, min(5, nota))
    comentario = dados.get('comentario', '').strip()

    avaliacao = Avaliacao.objects.create(
        livro=livro,
        usuario=usuario,
        nota=nota,
        comentario=comentario
    )

    return JsonResponse({
        "mensagem": "Avaliação enviada com sucesso!",
        "avaliacao": avaliacao.to_dict()
    }, status=201)


@csrf_exempt
def livro_download(request, livro_id):
    """Entrega o arquivo PDF/RPG para download (GET) ou registra contagem de download (POST)."""
    livro = Livro.objects.filter(id=livro_id).first()
    if not livro:
        return JsonResponse({"erro": "Grimório não encontrado."}, status=404)

    if request.method == 'POST':
        livro.downloads += 1
        livro.save(update_fields=['downloads'])
        return JsonResponse({
            "mensagem": "Download registrado com sucesso!",
            "downloads": livro.downloads,
            "arquivo_url": livro.arquivo_url
        })

    if request.method != 'GET':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    # Localiza o arquivo físico no disco
    uploads_rpgs = FRONTEND_DIR / 'uploads' / 'rpgs'
    caminho_arquivo = None

    # 1. Procura pelo padrão livro_<id>_*
    if uploads_rpgs.exists():
        encontrados = sorted(uploads_rpgs.glob(f"livro_{livro.id}_*"))
        if encontrados:
            caminho_arquivo = encontrados[0]

    # 2. Fallback: tenta resolver pelo campo arquivo_url salvo no banco
    if not caminho_arquivo and livro.arquivo_url:
        rel = livro.arquivo_url.replace('\\', '/').lstrip('/')
        rel = re.sub(r'^(?:\.\./)+', '', rel)
        if rel.startswith('media/'):
            rel = 'uploads/' + rel[6:]
        candidato = FRONTEND_DIR / rel
        if candidato.is_file():
            caminho_arquivo = candidato

    if not caminho_arquivo or not caminho_arquivo.is_file():
        return JsonResponse({"erro": "Arquivo PDF não encontrado no servidor."}, status=404)

    livro.downloads += 1
    livro.save(update_fields=['downloads'])

    content_type, _ = mimetypes.guess_type(str(caminho_arquivo))
    # Remove o prefixo interno livro_<id>_ ou timestamp_ para um nome limpo no download
    nome_download = re.sub(r'^(?:livro_\d+_|\d+_)', '', caminho_arquivo.name) or caminho_arquivo.name
    return FileResponse(
        open(caminho_arquivo, 'rb'),
        as_attachment=True,
        filename=nome_download,
        content_type=content_type or 'application/pdf'
    )


def catalogo_completo(request):
    """Retorna grimórios agrupados por tipo de jogo e estatísticas gerais."""
    livros = Livro.objects.select_related('usuario_submissao').filter(status_aprovacao='aprovado', oculto=False).order_by('id')
    grupos = {}
    total_compra = 0
    total_financiamento = 0

    for l in livros:
        tipo = l.tipo_jogo or 'Outros'
        if tipo not in grupos:
            grupos[tipo] = []
        grupos[tipo].append(l.to_dict())

        if l.tipo_link == 'compra':
            total_compra += 1
        elif l.tipo_link == 'financiamento':
            total_financiamento += 1

    return JsonResponse({
        "total_livros": livros.count(),
        "total_compra": total_compra,
        "total_financiamento": total_financiamento,
        "grupos_por_tipo": grupos
    })


def tipos_jogo(request):
    """Lista todos os tipos de jogo com descrições e contagens."""
    contagens = Livro.objects.filter(status_aprovacao='aprovado').values('tipo_jogo').annotate(total=Count('id')).order_by('-total')
    
    icones_descricoes = {
        'JJRPG': {
            'icone': '⚔️🌸',
            'descricao': 'RPGs de mesa no estilo japonês e anime (como Fabula Ultima, Ryuutama e Kamigakari), focados em narrativa heróica e combates em turnos.'
        },
        'Fantasia Medieval': {
            'icone': '🐉⚔️',
            'descricao': 'Mundos clássicos de espadas, masmorras, dragões e magia ancestral (D&D 5E, Tormenta 20, Pathfinder 2E, Old Dragon e Ghanor).'
        },
        'Horror Cósmico': {
            'icone': '🐙🕯️',
            'descricao': 'Investigação sobrenatural, conspirações, loucura e horrores indescritíveis (Chamado de Cthulhu, Ordem Paranormal, Kult e Delta Green).'
        },
        'Cyberpunk': {
            'icone': '🦾🏙️',
            'descricao': 'Alta tecnologia, baixa qualidade de vida, megacorporações, implantes neurais e viagens estelares (Cyberpunk RED, Mothership, Alien e Lancer).'
        }
    }

    resultado = []
    for item in contagens:
        tj = item['tipo_jogo']
        info = icones_descricoes.get(tj, {'icone': '🎲📜', 'descricao': f'Grimórios e suplementos focados no estilo {tj}.'})
        resultado.append({
            'tipo_jogo': tj,
            'total': item['total'],
            'icone': info['icone'],
            'descricao': info['descricao']
        })

    return JsonResponse(resultado, safe=False)


# ================= SUBMISSÃO E MODERAÇÃO DE RPGs (CONTEÚDOS DE FÃS / RPG AUTORAL) =================

@csrf_exempt
def livro_submeter(request):
    """
    Submissão de arquivos de RPG e conteúdos autorais/fãs por usuários.
    Enviado para os administradores avaliarem antes de entrar no catálogo.
    """
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    if request.content_type and 'multipart/form-data' in request.content_type:
        dados = request.POST
        arquivos = request.FILES
    else:
        try:
            dados = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            dados = {}
        arquivos = {}

    titulo = dados.get('titulo', '').strip()
    autor = dados.get('autor', '').strip()
    sistema = dados.get('sistema', 'Sistema Próprio').strip() or 'Sistema Próprio'
    tipo_jogo = dados.get('tipo_jogo', 'Fantasia Medieval').strip() or 'Fantasia Medieval'
    categoria = dados.get('categoria', 'RPG Autoral / Próprio').strip() or 'RPG Autoral / Próprio'
    sinopse = dados.get('sinopse', '').strip() or dados.get('descricao', '').strip()
    tags = dados.get('tags', '').strip()
    link_compra = dados.get('link_compra', '').strip() or None
    tipo_link = dados.get('tipo_link', '').strip() or None
    usuario_id = dados.get('usuario_id')
    usuario_email = dados.get('usuario_email', '').strip().lower()
    usuario_nome = dados.get('usuario_nome', '').strip()
    capa_url = dados.get('capa_url', '').strip()
    arquivo_url = dados.get('arquivo_url', '').strip()

    if not titulo or not autor or not sinopse:
        return JsonResponse({"erro": "Título, autor e descrição da obra são obrigatórios."}, status=400)

    # Aceitando somente conteúdos criados por fãs ou RPG próprio / autoral
    termos_aceitos = ['fã', 'fan', 'autoral', 'próprio', 'proprio', 'homebrew', 'suplemento', 'aventura']
    if not any(t in categoria.lower() for t in termos_aceitos):
        categoria = f"{categoria} (Conteúdo de Fã)"

    usuario = None
    if usuario_id and str(usuario_id).isdigit():
        usuario = Usuario.objects.filter(id=int(usuario_id)).first()
    if not usuario and usuario_email:
        usuario = Usuario.objects.filter(email__iexact=usuario_email).first()
    if not usuario and usuario_nome:
        usuario = Usuario.objects.filter(nome__iexact=usuario_nome).first()

    # Se a conta foi criada no modo offline do navegador (possui email/nome válido), sincroniza no banco
    if not usuario and (usuario_email or usuario_nome):
        email_sync = usuario_email or f"aventureiro_{int(time.time())}@draconica.local"
        nome_sync = usuario_nome or email_sync.split('@')[0]
        usuario, _ = Usuario.objects.get_or_create(
            email=email_sync,
            defaults={
                'nome': nome_sync,
                'avatar': '⚔️',
                'bio': 'Aventureiro da Biblioteca Dracônica.',
                'status_jogo': 'disponivel',
            }
        )

    if not usuario:
        return JsonResponse({"erro": "Conta não encontrada. Entre em uma conta ou Crie para enviar um livro."}, status=401)

    try:
        # Salva imagem de capa se enviada
        if 'capa_arquivo' in arquivos:
            capa_file = arquivos['capa_arquivo']
            nome_capa = f"capa_{int(time.time())}_{re.sub(r'[^a-zA-Z0-9_\-\.]', '_', capa_file.name)}"
            destino_capa = FRONTEND_DIR / 'uploads' / 'capas' / nome_capa
            destino_capa.parent.mkdir(parents=True, exist_ok=True)
            with open(destino_capa, 'wb+') as f:
                for chunk in capa_file.chunks():
                    f.write(chunk)
            capa_url = f"../uploads/capas/{nome_capa}"

        if not capa_url:
            capa_url = buscar_e_baixar_capa_publica(titulo, autor)

        livro = Livro.objects.create(
            titulo=titulo,
            autor=autor,
            sistema=sistema,
            tipo_jogo=tipo_jogo,
            categoria=categoria,
            sinopse=sinopse,
            tags=tags,
            capa_url=capa_url,
            arquivo_url=arquivo_url,
            link_compra=link_compra,
            tipo_link=tipo_link,
            status_aprovacao='pendente',
            usuario_submissao=usuario
        )

        # Salva arquivo de RPG enviado (PDF, ZIP, etc.) e converte em link direto de download
        if 'arquivo' in arquivos:
            arq = arquivos['arquivo']
            nome_limpo = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', arq.name)
            nome_arquivo = f"livro_{livro.id}_{nome_limpo}"
            destino = FRONTEND_DIR / 'uploads' / 'rpgs' / nome_arquivo
            destino.parent.mkdir(parents=True, exist_ok=True)
            with open(destino, 'wb+') as f:
                for chunk in arq.chunks():
                    f.write(chunk)
            livro.arquivo_url = f"/api/livros/{livro.id}/download"
            livro.save(update_fields=['arquivo_url'])
    except Exception as e:
        return JsonResponse({"erro": f"Erro interno ao salvar o livro/PDF: {str(e)}"}, status=500)

    return JsonResponse({
        "mensagem": "Seu RPG ou conteúdo de fã foi enviado com sucesso para a moderação! Os administradores analisarão seu material em breve.",
        "id": livro.id,
        "download_url": livro.arquivo_url,
        "livro": livro.to_dict()
    }, status=201)


def livro_submissoes(request):
    """Lista as submissões de RPG enviadas para moderação."""
    usuario_id = request.GET.get('usuario_id')
    apenas_pendentes = request.GET.get('apenas_pendentes', '').lower() == 'true'
    admin_id = request.GET.get('admin_id')
    admin_email = request.GET.get('admin_email', '').strip().lower()

    qs = Livro.objects.all().order_by('-data_criacao')

    if usuario_id and str(usuario_id).isdigit():
        qs = qs.filter(usuario_submissao_id=int(usuario_id))
    elif apenas_pendentes:
        qs = qs.filter(status_aprovacao='pendente')
    else:
        # Modo Administrador
        eh_adm = False
        if admin_email == 'admbiblioteca@gmail.com':
            eh_adm = True
        elif admin_id and str(admin_id).isdigit():
            adm = Usuario.objects.filter(id=int(admin_id)).first()
            eh_adm = bool(adm and adm.eh_administrador())

        if eh_adm:
            qs = qs.exclude(usuario_submissao__isnull=True) | qs.filter(status_aprovacao='pendente')
        else:
            qs = qs.filter(status_aprovacao='pendente')

    return JsonResponse([l.to_dict() for l in qs], safe=False)


@csrf_exempt
def livro_moderar(request, livro_id):
    """Aprova ou rejeita uma submissão de RPG feita por usuário."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    acao = dados.get('acao', '').lower()
    motivo = dados.get('motivo', '').strip()

    livro = Livro.objects.filter(id=livro_id).first()
    if not livro:
        return JsonResponse({"erro": "Submissão de RPG não encontrada."}, status=404)

    if acao == 'aprovar':
        livro.status_aprovacao = 'aprovado'
        livro.motivo_rejeicao = ''
        livro.save()
        return JsonResponse({
            "mensagem": f"O grimório '{livro.titulo}' foi APROVADO com sucesso e agora está disponível no catálogo oficial!",
            "livro": livro.to_dict()
        })
    elif acao == 'rejeitar':
        livro.status_aprovacao = 'rejeitado'
        livro.motivo_rejeicao = motivo or 'Não atende às diretrizes de conteúdo autoral ou de fã da guilda.'
        livro.save()
        return JsonResponse({
            "mensagem": f"A submissão '{livro.titulo}' foi rejeitada pelos administradores.",
            "livro": livro.to_dict()
        })
    else:
        return JsonResponse({"erro": "Ação inválida. Use 'aprovar' ou 'rejeitar'."}, status=400)


# ================= ROTAS DO FÓRUM DA TAVERNA =================

@csrf_exempt
def forum_topicos(request):
    """Lista ou cria tópicos de discussão na taverna."""
    if request.method == 'GET':
        sistema = request.GET.get('sistema', '').strip()
        busca = request.GET.get('busca', '').strip()

        qs = ForumTopico.objects.all().order_by('-data_criacao')

        if sistema and sistema != 'Todos':
            qs = qs.filter(sistema__iexact=sistema)

        if busca:
            qs = qs.filter(Q(titulo__icontains=busca) | Q(conteudo__icontains=busca) | Q(autor__icontains=busca))

        return JsonResponse([t.to_dict() for t in qs], safe=False)

    elif request.method == 'POST':
        try:
            dados = json.loads(request.body.decode('utf-8')) if request.body else {}
        except Exception:
            dados = {}

        titulo = dados.get('titulo', '').strip()
        conteudo = dados.get('conteudo', '').strip()
        autor = dados.get('autor', 'Bardo Viajante').strip() or 'Bardo Viajante'
        sistema = dados.get('sistema', 'Geral').strip() or 'Geral'

        if not titulo or not conteudo:
            return JsonResponse({"erro": "Título e conteúdo do tópico são obrigatórios."}, status=400)

        topico = ForumTopico.objects.create(
            titulo=titulo,
            conteudo=conteudo,
            autor=autor,
            sistema=sistema
        )

        return JsonResponse({
            "mensagem": "Tópico criado com sucesso!",
            "id": topico.id,
            "topico": topico.to_dict()
        }, status=201)

    return JsonResponse({"erro": "Método não permitido"}, status=405)


def forum_topico_detail(request, topico_id):
    """Retorna detalhes de um tópico e seus comentários."""
    topico = ForumTopico.objects.filter(id=topico_id).first()
    if not topico:
        return JsonResponse({"erro": "Tópico não encontrado."}, status=404)
    return JsonResponse(topico.to_dict(include_comentarios=True))


@csrf_exempt
def forum_topico_comentarios(request, topico_id):
    """Envia um comentário / avaliação com estrelas em um tópico."""
    if request.method != 'POST':
        return JsonResponse({"erro": "Método não permitido"}, status=405)

    topico = ForumTopico.objects.filter(id=topico_id).first()
    if not topico:
        return JsonResponse({"erro": "Tópico não encontrado."}, status=404)

    try:
        dados = json.loads(request.body.decode('utf-8')) if request.body else {}
    except Exception:
        dados = {}

    usuario = dados.get('usuario', 'Mochileiro').strip() or 'Mochileiro'
    avatar = dados.get('avatar', '').strip()
    texto = dados.get('texto', '').strip()
    parent_id = dados.get('parent_id')
    try:
        avaliacao = int(dados.get('avaliacao', 5))
    except (ValueError, TypeError):
        avaliacao = 5
    avaliacao = max(1, min(5, avaliacao))

    if not texto:
        return JsonResponse({"erro": "O comentário não pode ser vazio."}, status=400)

    parent = None
    if parent_id and str(parent_id).isdigit():
        parent = ForumComentario.objects.filter(id=int(parent_id), topico=topico).first()

    if not avatar:
        u = Usuario.objects.filter(nome__iexact=usuario).first()
        avatar = u.avatar if (u and u.avatar) else '/imagens/avatar-padrao.svg'

    comentario = ForumComentario.objects.create(
        topico=topico,
        parent=parent,
        usuario=usuario,
        avatar=avatar,
        texto=texto,
        avaliacao=avaliacao
    )

    return JsonResponse({
        "mensagem": "Comentário enviado com sucesso!",
        "comentario": comentario.to_dict(include_respostas=True),
        "comentarios": topico.to_dict(include_comentarios=True)['comentarios']
    }, status=201)
