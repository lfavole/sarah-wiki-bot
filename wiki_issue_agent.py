#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wiki_issue_agent.py — Agent MediaWiki/Fandom autonome piloté par GitHub Issues & fil de discussion.
"""

import os
import json
import time
import subprocess
import sys
from smolagents import ToolCallingAgent, DuckDuckGoSearchTool, VisitWebpageTool, LiteLLMModel, tool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from userscripts.client import MediaWikiClient

client = MediaWikiClient(dual_sync=True)

# ==============================================================================
# 1. OUTILS SPÉCIALISÉS
# ==============================================================================
@tool
def read_page(title: str) -> str:
    """Lit le contenu wikitexte d'une page sur le wiki local.
    Args:
        title: Titre exact de la page (ex: 'Accueil', 'Modèle:Infobox Chanson').
    """
    return client.local.get_article_wikitext(title) or "PAGE_INEXISTANTE"

@tool
def save_page(title: str, content: str, summary: str) -> str:
    """Crée ou met à jour une page de manière sécurisée (avec verrouillage optimiste) sur les deux wikis.
    Args:
        title: Titre exact de la page.
        content: Code source complet.
        summary: Résumé de la modification.
    """
    ok = client.safe_update_page(title, lambda cur, _st: content, summary=summary)
    return f"Succès de la mise à jour de '{title}' sur les deux wikis." if ok else f"Échec de mise à jour pour '{title}'."

@tool
def run(cmd: str) -> str:
    """Exécute une commande shell/bash générale dans le dépôt. À utiliser pour toute tâche ou script non couvert par un outil dédié.
    Args:
        cmd: Commande bash à exécuter (ex: 'python3 update_views_cache.py').
    """
    try:
        res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=120)
        # Fusion stdout + stderr dans une seule sortie
        output = res.stdout
        if res.stderr:
            output += ("\n" if output else "") + res.stderr
        return f"CODE: {res.returncode}\n{output}"[:8000]
    except Exception as e:
        return f"Erreur : {str(e)}"

@tool
def read_file(path: str) -> str:
    """Lit le contenu d'un fichier local du dépôt.
    Args:
        path: Chemin relatif du fichier (ex: '.github/workflows/agent_wiki.yml').
    """
    if not os.path.exists(path):
        return f"Erreur : '{path}' introuvable."
    with open(path, "r", encoding="utf-8") as f:
        return f.read()

@tool
def write_file(path: str, content: str) -> str:
    """Écrit ou remplace le contenu complet d'un fichier local du dépôt.
    Args:
        path: Chemin relatif du fichier à modifier ou créer.
        content: Contenu texte complet du fichier.
    """
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Fichier '{path}' enregistré avec succès."

@tool
def bg_task(cmd: str, task_name: str = "") -> str:
    """Lance une tâche longue en arrière-plan dans un fichier de log unique dédié (ex: tache_nom.log).
    Args:
        cmd: Commande à exécuter.
        task_name: Nom unique de la tâche (ou laisser vide pour un nom avec timestamp automatique).
    """
    if not task_name:
        task_name = f"task_{int(time.time())}"
    log_file = f"tache_{task_name}.log"
    proc = subprocess.Popen(f"{cmd} > {log_file} 2>&1", shell=True, start_new_session=True)
    return f"Tâche '{task_name}' lancée. PID={proc.pid}. Logs dans '{log_file}'."

@tool
def check_bg(task_name: str) -> str:
    """Vérifie le statut et les derniers logs d'une tâche de fond dédiée.
    Args:
        task_name: Nom de la tâche.
    """
    log_file = f"tache_{task_name}.log"
    etat = subprocess.run(f"ps aux | grep '{task_name}' | grep -v grep", shell=True, capture_output=True, text=True)
    logs_txt = (
        subprocess.run(["tail", "-n", "30", log_file], capture_output=True, text=True).stdout
        if os.path.exists(log_file)
        else "Aucun log."
    )
    return f"PROCESSUS:\n{etat.stdout}\nDERNIERS LOGS ({log_file}):\n{logs_txt}"

@tool
def sleep(seconds: int) -> str:
    """Met en pause l'exécution pendant un nombre de secondes (max 3600s = 1h).
    Args:
        seconds: Nombre de secondes à attendre.
    """
    sec = min(max(int(seconds), 1), 3600)
    time.sleep(sec)
    return f"Pause de {sec} secondes effectuée."

@tool
def wait_pid(pid: int, timeout_secondes: int = 300, task_name: str = "") -> str:
    """Attend en local (sans consommer de quota IA) qu'un processus en arrière-plan (PID) se termine (max 1h).
    Args:
        pid: Le numéro du processus retourné par bg_task.
        timeout_secondes: Temps d'attente maximum en secondes (défaut: 300s).
        task_name: Optionnel, nom unique de la tâche utilisé lors de l'appel à bg_task.
    """
    timeout_secondes = min(max(int(timeout_secondes), 1), 3600)
    log_file = f"tache_{task_name}.log" if task_name else "tache_fond.log"
    if not task_name and not os.path.exists(log_file):
        import glob as _glob
        logs_candidates = sorted(_glob.glob("tache_*.log"), key=os.path.getmtime, reverse=True)
        if logs_candidates:
            log_file = logs_candidates[0]
    debut = time.time()
    while time.time() - debut < timeout_secondes:
        etat = subprocess.run(["ps", "-p", str(pid)], capture_output=True, text=True)
        if str(pid) not in etat.stdout:
            logs_txt = subprocess.run(["tail", "-n", "40", log_file], capture_output=True, text=True).stdout if os.path.exists(log_file) else ""
            duree = int(time.time() - debut)
            return f"TERMINÉ en {duree}s (PID {pid} arrêté).\nDERNIERS LOGS ({log_file}) :\n{logs_txt}"
        time.sleep(5)

    logs_txt = subprocess.run(["tail", "-n", "30", log_file], capture_output=True, text=True).stdout if os.path.exists(log_file) else ""
    return f"TIMEOUT : Le PID {pid} tourne encore après {timeout_secondes}s.\nLOGS ACTUELS ({log_file}) :\n{logs_txt}"

@tool
def post_comment(message: str) -> str:
    """Publie immédiatement un commentaire dans la discussion de l'Issue GitHub en cours.
    Utile pour signaler une avancée importante en direct, poser une question à l'admin ou partager un lien.
    Args:
        message: Le texte du commentaire (format Markdown supporté).
    """
    try:
        import requests
        token = os.environ.get("ADMIN_PAT") or os.environ.get("GITHUB_PAT") or os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        issue_num = os.environ.get("ISSUE_NUMBER")

        if not all([token, repo, issue_num]):
            return "Erreur : variables d'environnement GitHub manquantes (ADMIN_PAT/GITHUB_PAT/GITHUB_TOKEN, GITHUB_REPOSITORY, ISSUE_NUMBER)."

        url = f"https://api.github.com/repos/{repo}/issues/{issue_num}/comments"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json"
        }
        rep = requests.post(url, json={"body": message}, headers=headers, timeout=15)
        if rep.status_code == 201:
            return "Commentaire publié sur l'Issue GitHub."
        return f"Échec publication commentaire ({rep.status_code}) : {rep.text[:200]}"
    except Exception as e:
        return f"Erreur lors de la publication du commentaire : {str(e)}"

@tool
def create_issue(title: str, body: str) -> str:
    """Crée une nouvelle Issue GitHub sur le dépôt pour signaler un problème ou planifier une sous-tâche.
    Args:
        title: Titre de l'Issue.
        body: Description détaillée.
    """
    try:
        import requests
        token = os.environ.get("ADMIN_PAT") or os.environ.get("GITHUB_PAT") or os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        if not token or not repo:
            return "Erreur : ADMIN_PAT/GITHUB_PAT ou GITHUB_REPOSITORY manquant dans l'environnement."
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        url = f"https://api.github.com/repos/{repo}/issues"
        payload = {"title": title, "body": body}
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        if resp.status_code == 201:
            data = resp.json()
            return f"Issue #{data.get('number')} créée avec succès : {data.get('html_url')}"
        return f"Erreur GitHub API ({resp.status_code}) : {resp.text}"
    except Exception as e:
        return f"Erreur lors de la création de l'Issue : {str(e)}"

@tool
def close_issue() -> str:
    """Ferme définitivement l'Issue GitHub en cours."""
    try:
        import requests
        token = os.environ.get("ADMIN_PAT") or os.environ.get("GITHUB_PAT") or os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        issue_num = os.environ.get("ISSUE_NUMBER")
        if not all([token, repo, issue_num]):
            return "Erreur : variables d'environnement GitHub manquantes."
        url = f"https://api.github.com/repos/{repo}/issues/{issue_num}"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        resp = requests.patch(url, json={"state": "closed"}, headers=headers, timeout=15)
        if resp.status_code == 200:
            return f"Issue #{issue_num} fermée avec succès."
        return f"Échec fermeture Issue ({resp.status_code}) : {resp.text}"
    except Exception as e:
        return f"Erreur lors de la fermeture de l'Issue : {str(e)}"

@tool
def commit_and_push(message: str) -> str:
    """Effectue un git add, git commit et git push sur le dépôt distant avec un nom/mail adapté au modèle IA.
    Args:
        message: Message du commit.
    """
    model_name = os.environ.get("CURRENT_MODEL_NAME", "AI Agent")
    if "gemini" in model_name.lower():
        uname, umail = "Gemini Agent", "gemini-bot@actions.github.com"
    elif "groq" in model_name.lower():
        uname, umail = "Groq Agent", "groq-bot@actions.github.com"
    elif "openrouter" in model_name.lower():
        uname, umail = "OpenRouter Agent", "openrouter-bot@actions.github.com"
    else:
        uname, umail = "Wiki Agent Bot", "bot@github.com"

    try:
        token = os.environ.get("ADMIN_PAT") or os.environ.get("GITHUB_PAT") or os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        if token and repo:
            subprocess.run(
                ["git", "remote", "set-url", "origin", f"https://x-access-token:{token}@github.com/{repo}.git"],
                capture_output=True,
            )

        subprocess.run(["git", "config", "user.name", uname], check=True)
        subprocess.run(["git", "config", "user.email", umail], check=True)
        subprocess.run(["git", "add", "."], check=True)
        subprocess.run(["git", "reset", "--", "bilan_session.json"], capture_output=True)
        for _tmp_log in [f for f in os.listdir(".") if f.startswith("tache_") and f.endswith(".log")]:
            subprocess.run(["git", "reset", "--", _tmp_log], capture_output=True)
        res_commit = subprocess.run(["git", "commit", "-m", message], capture_output=True, text=True)
        if res_commit.returncode != 0 and "nothing to commit" not in res_commit.stdout:
            return f"Commit échoué : {res_commit.stderr or res_commit.stdout}"
        subprocess.run(["git", "fetch", "origin", "main"], capture_output=True, text=True)
        reb = subprocess.run(["git", "pull", "--rebase", "-X", "theirs", "origin", "main"], capture_output=True, text=True)
        if reb.returncode != 0:
            subprocess.run(["git", "rebase", "--abort"], capture_output=True, text=True)
            subprocess.run(["git", "pull", "--no-rebase", "-X", "ours", "origin", "main"], capture_output=True, text=True)
        subprocess.run(["git", "push"], check=True, capture_output=True, text=True)
        return f"Commit & Push réussis en tant que '{uname} <{umail}>'."
    except Exception as e:
        return f"Erreur git : {str(e)}"
    finally:
        if repo and not os.environ.get("GITHUB_ACTIONS"):
            subprocess.run(
                ["git", "remote", "set-url", "origin", f"https://github.com/{repo}.git"],
                capture_output=True,
            )

# ==============================================================================
# 2. MODÈLES & EXÉCUTION
# ==============================================================================
MODELES_GRATUITS = [
    # 1. Google AI Studio (1M tokens de contexte) — modèles récents prioritaires
    ("gemini/gemini-4-hydrogen", "GEMINI_API_KEY"),
    ("gemini/gemini-3.8-flash", "GEMINI_API_KEY"),
    ("gemini/gemini-3.5-flash-lite", "GEMINI_API_KEY"),
    ("gemini/gemini-2.5-flash", "GEMINI_API_KEY"),
    ("gemini/gemini-2.0-flash", "GEMINI_API_KEY"),

    # 2. OpenRouter (grands contextes 200k–1M, support Tools vérifié)
    ("openrouter/nvidia/nemotron-3-ultra-550b-a55b:free", "OPENROUTER_API_KEY"),
    ("openrouter/openrouter/free", "OPENROUTER_API_KEY"),

    # 3. Groq (ultra-rapide)
    ("groq/openai/gpt-oss-120b", "GROQ_API_KEY"),
    ("groq/openai/gpt-oss-20b", "GROQ_API_KEY"),
    ("groq/llama-3.3-70b-versatile", "GROQ_API_KEY"),
    ("groq/llama-3.1-8b-instant", "GROQ_API_KEY"),
]

instructions_agent = """
Tu es l'ingénieur logiciel et administrateur expert du projet Sara'h Wiki.
Règles strictes :
1. Si tu ne peux pas faire quelque chose avec les outils spécialisés, utilise `run` pour exécuter n'importe quelle commande bash ou script Python.
2. Commit et Push au fur et à mesure avec un message clair via `commit_and_push`.
3. Tu peux publier des commentaires en direct avec `post_comment`, créer des sous-tâches avec `create_issue`, lire des fichiers avec `read_file`, ou fermer l'Issue avec `close_issue`.
4. FORMAT OBLIGATOIRE DE TA RÉPONSE FINALE :
   - Commence par 'STATUT: TERMINE' si toute la demande est accomplie.
   - Commence par 'STATUT: EN_COURS' s'il reste des éléments à traiter, suivi d'un résumé technique.
"""

issue_num = os.environ.get("ISSUE_NUMBER", "1")
os.makedirs("etat_taches", exist_ok=True)
fichier_etat = f"etat_taches/issue_{issue_num}.txt"

historique = ""
if os.path.exists(fichier_etat):
    with open(fichier_etat, "r", encoding="utf-8") as f:
        historique = f.read()

commentaires_issue = os.environ.get("ISSUE_COMMENTS", "").strip()

consigne = f"""
MISSION INITIALE (GitHub Issue #{issue_num}) : {os.environ.get('ISSUE_TITLE', 'Tâche Wiki')}
DÉTAILS INITIAUX :
{os.environ.get('ISSUE_BODY', '')}

FIL DE DISCUSSION ET COMMENTAIRES DE L'ISSUE :
{commentaires_issue if commentaires_issue else "Aucun commentaire pour le moment."}

MÉMOIRE TECHNIQUE DES SESSIONS PRÉCÉDENTES :
{historique if historique else "Aucune (première session)."}

RÈGLE DE PRIORITÉ :
- Applique en priorité les consignes récentes de l'ADMIN dans le fil de discussion.
- Si un besoin n'a pas d'outil spécifique, utilise `run`. Fais `commit_and_push` fréquemment.
"""

resultat = None
modele_utilise = "Aucun"
erreurs_api = []

for model_id, env_var in MODELES_GRATUITS:
    cle = os.environ.get(env_var)
    if not cle:
        continue
    os.environ["CURRENT_MODEL_NAME"] = model_id
    try:
        print(f"Tentative avec le modèle : {model_id}")
        # Ajouter un délai pour les modèles Gemini pour éviter les limites de taux
        if model_id.startswith("gemini/"):
            print("Délai de 10 secondes pour le modèle Gemini...")
            time.sleep(10)
        # Éviter le blocage backoff exponentiel de 220s sur Groq (429 TPM)
        retries = 0 if model_id.startswith("groq/") else 1
        model = LiteLLMModel(
            model_id=model_id,
            api_key=cle,
            timeout=60,
            num_retries=retries
        )
        agent = ToolCallingAgent(
            tools=[
                DuckDuckGoSearchTool(),
                VisitWebpageTool(),
                read_page,
                save_page,
                read_file,
                write_file,
                run,
                bg_task,
                check_bg,
                sleep,
                wait_pid,
                post_comment,
                create_issue,
                close_issue,
                commit_and_push,
            ],
            model=model,
            instructions=instructions_agent,
            max_steps=100
        )
        resultat = str(agent.run(consigne))
        modele_utilise = model_id
        break
    except Exception as e:
        erreurs_api.append(f"{model_id} -> {str(e)[:180]}")
        print(f"Échec sur {model_id}, basculement sur le suivant...")

if resultat is not None:
    est_fini = "STATUT: TERMINE" in resultat
    en_tete = f"✅ **Mission terminée** *(via `{modele_utilise}`)*" if est_fini else f"🔄 **Session terminée — tâche en cours** *(via `{modele_utilise}`)*"
    message_final = f"{en_tete}\n\n{resultat}"
else:
    est_fini = False
    details_err = "\n".join(f"- `{err}`" for err in erreurs_api)
    message_final = (
        "⏸️ **Tous les fournisseurs d'IA ont atteint leur quota temporaire (ou aucune clé valide n'est configurée).**\n\n"
        f"Détails :\n{details_err}\n\n"
        "Les pages déjà traitées sont sauvegardées. L'agent reprendra automatiquement au prochain réveil."
    )
    resultat = f"{message_final}\n\nDernier état connu :\n{historique}"

with open(fichier_etat, "w", encoding="utf-8") as f:
    f.write(resultat)

with open("bilan_session.json", "w", encoding="utf-8") as f:
    json.dump({"fini": est_fini, "message": message_final}, f, ensure_ascii=False)