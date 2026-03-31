"""
Módulo de internacionalização do IA Assistant Plugin.

Usa QCoreApplication.translate() — o mesmo mecanismo do QGIS — 
para apresentar a interface no idioma em que o QGIS está rodando.

Idiomas suportados:
  pt  (Português) — padrão / fallback
  en  (English)
  es  (Español)
  fr  (Français)
  de  (Deutsch)
"""

from qgis.PyQt.QtCore import QLocale, QCoreApplication

# Contexto de tradução (nome do plugin)
CTX = "IAAssistant"

# ──────────────────────────────────────────────────────────────────
# Tabela de strings traduzidas
# Estrutura: STRINGS[chave][locale_2_letras] = texto
# ──────────────────────────────────────────────────────────────────
STRINGS = {
    # ── Título e rótulos gerais ──────────────────────────────────
    "plugin_title":             {"pt": "LLM-GeoAssistant",
                                 "en": "LLM-GeoAssistant",
                                 "es": "LLM-GeoAssistant",
                                 "fr": "LLM-GeoAssistant",
                                 "de": "LLM-GeoAssistant"},
    "menu_name":                {"pt": "&LLM-GeoAssistant",
                                 "en": "&LLM-GeoAssistant",
                                 "es": "&LLM-GeoAssistant",
                                 "fr": "&LLM-GeoAssistant",
                                 "de": "&LLM-GeoAssistant"},
    "toolbar_name":             {"pt": "LLM-GeoAssistant",
                                 "en": "LLM-GeoAssistant",
                                 "es": "LLM-GeoAssistant",
                                 "fr": "LLM-GeoAssistant",
                                 "de": "LLM-GeoAssistant"},

    # ── Aviso de segurança ───────────────────────────────────────
    "security_warning":         {"pt": "🔒 DADOS SENSÍVEIS: Você controla completamente quais dados são compartilhados",
                                 "en": "🔒 SENSITIVE DATA: You fully control which data is shared",
                                 "es": "🔒 DATOS SENSIBLES: Usted controla completamente qué datos se comparten",
                                 "fr": "🔒 DONNÉES SENSIBLES: Vous contrôlez entièrement les données partagées",
                                 "de": "🔒 SENSIBLE DATEN: Sie kontrollieren vollständig, welche Daten geteilt werden"},

    # ── Labels de API / uso ──────────────────────────────────────
    "api_provider":             {"pt": "Provedor de API:",
                                 "en": "API Provider:",
                                 "es": "Proveedor de API:",
                                 "fr": "Fournisseur d'API:",
                                 "de": "API-Anbieter:"},
    "configure_api":            {"pt": "Configurar API",
                                 "en": "Configure API",
                                 "es": "Configurar API",
                                 "fr": "Configurer l'API",
                                 "de": "API konfigurieren"},
    "usage_none":               {"pt": "📊 Tokens: nenhuma chamada ainda",
                                 "en": "📊 Tokens: no calls yet",
                                 "es": "📊 Tokens: sin llamadas aún",
                                 "fr": "📊 Tokens: aucun appel encore",
                                 "de": "📊 Token: noch keine Aufrufe"},
    "usage_quota_tip":          {"pt": "Clique para ver detalhes de uso e quota",
                                 "en": "Click for usage and quota details",
                                 "es": "Haga clic para ver detalles de uso y cuota",
                                 "fr": "Cliquez pour les détails d'utilisation",
                                 "de": "Klicken für Nutzungs- und Kontingentdetails"},
    "quota_bar_tip":            {"pt": "Uso da quota diária de requisições",
                                 "en": "Daily request quota usage",
                                 "es": "Uso de la cuota diaria de solicitudes",
                                 "fr": "Utilisation du quota quotidien de requêtes",
                                 "de": "Tägliches Anfragekontingent"},

    # ── Checkboxes ───────────────────────────────────────────────
    "share_metadata":           {"pt": "Compartilhar metadados completos",
                                 "en": "Share full metadata",
                                 "es": "Compartir metadatos completos",
                                 "fr": "Partager les métadonnées complètes",
                                 "de": "Vollständige Metadaten teilen"},
    "share_data":               {"pt": "Compartilhar dados das camadas",
                                 "en": "Share layer data",
                                 "es": "Compartir datos de capas",
                                 "fr": "Partager les données des couches",
                                 "de": "Ebenendaten teilen"},
    "sample_limit_label":       {"pt": "Limite de amostras por camada:",
                                 "en": "Sample limit per layer:",
                                 "es": "Límite de muestras por capa:",
                                 "fr": "Limite d'échantillons par couche:",
                                 "de": "Muster-Limit pro Ebene:"},
    "share_spatial":            {"pt": "Compartilhar análise espacial",
                                 "en": "Share spatial analysis",
                                 "es": "Compartir análisis espacial",
                                 "fr": "Partager l'analyse spatiale",
                                 "de": "Räumliche Analyse teilen"},
    "include_selected":         {"pt": "Incluir feições selecionadas",
                                 "en": "Include selected features",
                                 "es": "Incluir entidades seleccionadas",
                                 "fr": "Inclure les entités sélectionnées",
                                 "de": "Ausgewählte Features einschließen"},

    # ── Sugestões ────────────────────────────────────────────────
    "suggestions_label":        {"pt": "Sugestões:",
                                 "en": "Suggestions:",
                                 "es": "Sugerencias:",
                                 "fr": "Suggestions:",
                                 "de": "Vorschläge:"},
    "use_suggestion":           {"pt": "Usar",
                                 "en": "Use",
                                 "es": "Usar",
                                 "fr": "Utiliser",
                                 "de": "Verwenden"},
    "attach_file_tip":          {"pt": "Anexar arquivo à conversa\nSuporta: CSV, XLSX, XLS, TXT, JSON\nO conteúdo será incluído no contexto enviado à IA",
                                 "en": "Attach file to conversation\nSupports: CSV, XLSX, XLS, TXT, JSON\nContent will be included in the context sent to the AI",
                                 "es": "Adjuntar archivo a la conversación\nSoporta: CSV, XLSX, XLS, TXT, JSON\nEl contenido se incluirá en el contexto enviado a la IA",
                                 "fr": "Joindre un fichier à la conversation\nSupporte: CSV, XLSX, XLS, TXT, JSON",
                                 "de": "Datei an Gespräch anhängen\nUnterstützt: CSV, XLSX, XLS, TXT, JSON"},

    # ── Prompt input ─────────────────────────────────────────────
    "prompt_placeholder":       {"pt": "Descreva sua tarefa... (Enter/Ctrl+Enter para enviar)",
                                 "en": "Describe your task... (Enter/Ctrl+Enter to send)",
                                 "es": "Describa su tarea... (Enter/Ctrl+Enter para enviar)",
                                 "fr": "Décrivez votre tâche... (Entrée/Ctrl+Entrée pour envoyer)",
                                 "de": "Beschreiben Sie Ihre Aufgabe... (Enter/Strg+Enter zum Senden)"},

    # ── Botões de ação ───────────────────────────────────────────
    "btn_send":                 {"pt": "Enviar",
                                 "en": "Send",
                                 "es": "Enviar",
                                 "fr": "Envoyer",
                                 "de": "Senden"},
    "btn_cancel":               {"pt": "Cancelar",
                                 "en": "Cancel",
                                 "es": "Cancelar",
                                 "fr": "Annuler",
                                 "de": "Abbrechen"},
    "btn_execute":              {"pt": "▶ Executar Código",
                                 "en": "▶ Run Code",
                                 "es": "▶ Ejecutar Código",
                                 "fr": "▶ Exécuter le Code",
                                 "de": "▶ Code ausführen"},
    "btn_execute_tip":          {"pt": "Executar o código Python gerado pela IA no QGIS",
                                 "en": "Execute the AI-generated Python code in QGIS",
                                 "es": "Ejecutar el código Python generado por la IA en QGIS",
                                 "fr": "Exécuter le code Python généré par l'IA dans QGIS",
                                 "de": "Den von der KI generierten Python-Code in QGIS ausführen"},
    "btn_copy_code":            {"pt": "📋 Copiar Código",
                                 "en": "📋 Copy Code",
                                 "es": "📋 Copiar Código",
                                 "fr": "📋 Copier le Code",
                                 "de": "📋 Code kopieren"},
    "btn_copy_tip":             {"pt": "Copiar o código Python para a área de transferência",
                                 "en": "Copy Python code to clipboard",
                                 "es": "Copiar el código Python al portapapeles",
                                 "fr": "Copier le code Python dans le presse-papiers",
                                 "de": "Python-Code in die Zwischenablage kopieren"},
    "btn_clear":                {"pt": "🗑️ Limpar",
                                 "en": "🗑️ Clear",
                                 "es": "🗑️ Limpiar",
                                 "fr": "🗑️ Effacer",
                                 "de": "🗑️ Löschen"},
    "btn_clear_tip":            {"pt": "Limpar conversa e liberar memória",
                                 "en": "Clear conversation and free memory",
                                 "es": "Limpiar conversación y liberar memoria",
                                 "fr": "Effacer la conversation et libérer la mémoire",
                                 "de": "Gespräch löschen und Speicher freigeben"},
    "btn_templates":            {"pt": "📋 Templates",
                                 "en": "📋 Templates",
                                 "es": "📋 Plantillas",
                                 "fr": "📋 Modèles",
                                 "de": "📋 Vorlagen"},
    "btn_export":               {"pt": "💾 Exportar",
                                 "en": "💾 Export",
                                 "es": "💾 Exportar",
                                 "fr": "💾 Exporter",
                                 "de": "💾 Exportieren"},
    "copied_feedback":          {"pt": "✅ Copiado!",
                                 "en": "✅ Copied!",
                                 "es": "✅ ¡Copiado!",
                                 "fr": "✅ Copié!",
                                 "de": "✅ Kopiert!"},

    # ── Status labels ────────────────────────────────────────────
    "status_no_api":            {"pt": "🔴 Nenhuma API configurada - Clique em 'Configurar API'",
                                 "en": "🔴 No API configured - Click 'Configure API'",
                                 "es": "🔴 Sin API configurada - Haga clic en 'Configurar API'",
                                 "fr": "🔴 Aucune API configurée - Cliquez sur 'Configurer l'API'",
                                 "de": "🔴 Keine API konfiguriert - Klicken Sie auf 'API konfigurieren'"},

    # ── Diálogos de execução de código ───────────────────────────
    "code_preview_title":       {"pt": "Preview do Código — Confirmar Execução",
                                 "en": "Code Preview — Confirm Execution",
                                 "es": "Vista previa del Código — Confirmar Ejecución",
                                 "fr": "Aperçu du Code — Confirmer l'Exécution",
                                 "de": "Code-Vorschau — Ausführung bestätigen"},
    "code_warning":             {"pt": "⚠️  <b>ATENÇÃO:</b> Código gerado por IA pode conter erros ou operações destrutivas.<br>Revise antes de executar. Esta ação não pode ser desfeita.",
                                 "en": "⚠️  <b>WARNING:</b> AI-generated code may contain errors or destructive operations.<br>Review before running. This action cannot be undone.",
                                 "es": "⚠️  <b>ADVERTENCIA:</b> El código generado por IA puede contener errores u operaciones destructivas.<br>Revise antes de ejecutar. Esta acción no se puede deshacer.",
                                 "fr": "⚠️  <b>ATTENTION:</b> Le code généré par l'IA peut contenir des erreurs.<br>Vérifiez avant d'exécuter. Cette action est irréversible.",
                                 "de": "⚠️  <b>ACHTUNG:</b> KI-generierter Code kann Fehler enthalten.<br>Vor der Ausführung prüfen. Diese Aktion kann nicht rückgängig gemacht werden."},
    "code_editable_hint":       {"pt": "💡 Você pode editar o código acima antes de executar.",
                                 "en": "💡 You can edit the code above before running.",
                                 "es": "💡 Puede editar el código anterior antes de ejecutar.",
                                 "fr": "💡 Vous pouvez modifier le code ci-dessus avant de l'exécuter.",
                                 "de": "💡 Sie können den obigen Code vor der Ausführung bearbeiten."},
    "btn_run":                  {"pt": "▶ Executar",
                                 "en": "▶ Run",
                                 "es": "▶ Ejecutar",
                                 "fr": "▶ Exécuter",
                                 "de": "▶ Ausführen"},

    # ── Anexar arquivos ──────────────────────────────────────────
    "attach_dialog_title":      {"pt": "Anexar arquivo à conversa",
                                 "en": "Attach file to conversation",
                                 "es": "Adjuntar archivo a la conversación",
                                 "fr": "Joindre un fichier à la conversation",
                                 "de": "Datei an Gespräch anhängen"},
    "attach_filter":            {"pt": "Arquivos de dados (*.csv *.xlsx *.xls *.txt *.json *.tsv);;CSV (*.csv);;Excel (*.xlsx *.xls);;Texto (*.txt);;JSON (*.json);;Todos (*.*)",
                                 "en": "Data files (*.csv *.xlsx *.xls *.txt *.json *.tsv);;CSV (*.csv);;Excel (*.xlsx *.xls);;Text (*.txt);;JSON (*.json);;All (*.*)",
                                 "es": "Archivos de datos (*.csv *.xlsx *.xls *.txt *.json *.tsv);;CSV (*.csv);;Excel (*.xlsx *.xls);;Texto (*.txt);;JSON (*.json);;Todos (*.*)",
                                 "fr": "Fichiers de données (*.csv *.xlsx *.xls *.txt *.json *.tsv);;CSV (*.csv);;Excel (*.xlsx *.xls);;Texte (*.txt);;JSON (*.json);;Tous (*.*)",
                                 "de": "Datendateien (*.csv *.xlsx *.xls *.txt *.json *.tsv);;CSV (*.csv);;Excel (*.xlsx *.xls);;Text (*.txt);;JSON (*.json);;Alle (*.*)"},
    "file_attached":            {"pt": "📎 <b>Arquivo anexado:</b>",
                                 "en": "📎 <b>File attached:</b>",
                                 "es": "📎 <b>Archivo adjunto:</b>",
                                 "fr": "📎 <b>Fichier joint:</b>",
                                 "de": "📎 <b>Datei angehängt:</b>"},
    "file_attached_note":       {"pt": "Será incluído no contexto da próxima mensagem.",
                                 "en": "Will be included in the context of the next message.",
                                 "es": "Se incluirá en el contexto del próximo mensaje.",
                                 "fr": "Sera inclus dans le contexte du prochain message.",
                                 "de": "Wird in den Kontext der nächsten Nachricht aufgenommen."},

    # ── Diálogo de limpar conversa ───────────────────────────────
    "clear_title":              {"pt": "Limpar Conversa",
                                 "en": "Clear Conversation",
                                 "es": "Limpiar Conversación",
                                 "fr": "Effacer la Conversation",
                                 "de": "Gespräch löschen"},
    "clear_confirm":            {"pt": "Tem certeza que deseja limpar todo o histórico?\n\nEsta ação não pode ser desfeita.",
                                 "en": "Are you sure you want to clear all history?\n\nThis action cannot be undone.",
                                 "es": "¿Está seguro de que desea borrar todo el historial?\n\nEsta acción no se puede deshacer.",
                                 "fr": "Voulez-vous vraiment effacer tout l'historique?\n\nCette action est irréversible.",
                                 "de": "Möchten Sie den gesamten Verlauf löschen?\n\nDiese Aktion kann nicht rückgängig gemacht werden."},

    # ── Aviso de privacidade ─────────────────────────────────────
    "privacy_title":            {"pt": "Aviso de Privacidade",
                                 "en": "Privacy Warning",
                                 "es": "Aviso de Privacidad",
                                 "fr": "Avertissement de Confidentialité",
                                 "de": "Datenschutzhinweis"},
    "privacy_msg":              {"pt": "ATENÇÃO: Ao usar esta ferramenta, você está enviando informações do seu projeto para servidores externos.\n\nNUNCA COMPARTILHE DADOS SENSÍVEIS OU CONFIDENCIAIS.\n\nVocê tem controle completo sobre quais dados são compartilhados através das opções abaixo.",
                                 "en": "WARNING: By using this tool, you are sending project information to external servers.\n\nNEVER SHARE SENSITIVE OR CONFIDENTIAL DATA.\n\nYou have full control over which data is shared through the options below.",
                                 "es": "ATENCIÓN: Al usar esta herramienta, está enviando información de su proyecto a servidores externos.\n\nNUNCA COMPARTA DATOS SENSIBLES O CONFIDENCIALES.\n\nTiene control total sobre qué datos se comparten a través de las opciones a continuación.",
                                 "fr": "ATTENTION: En utilisant cet outil, vous envoyez des informations de projet à des serveurs externes.\n\nNE PARTAGEZ JAMAIS DE DONNÉES SENSIBLES OU CONFIDENTIELLES.\n\nVous avez un contrôle total sur les données partagées.",
                                 "de": "ACHTUNG: Bei der Verwendung dieses Tools senden Sie Projektinformationen an externe Server.\n\nTEILEN SIE NIEMALS SENSIBLE ODER VERTRAULICHE DATEN.\n\nSie haben die vollständige Kontrolle über die geteilten Daten."},

    # ── Export ───────────────────────────────────────────────────
    "export_as":                {"pt": "Exportar como",
                                 "en": "Export as",
                                 "es": "Exportar como",
                                 "fr": "Exporter en",
                                 "de": "Exportieren als"},
}


def _get_locale() -> str:
    """Retorna código de 2 letras do locale atual do QGIS/Qt."""
    try:
        locale = QLocale().name()          # ex: "pt_BR", "en_US", "es_ES"
        return locale[:2].lower()          # ex: "pt", "en", "es"
    except Exception:
        return "pt"


def tr(key: str) -> str:
    """
    Retorna a string traduzida para o locale atual.
    
    Prioridade:
      1. Locale exato (2 letras)
      2. Fallback para Português ("pt")
      3. Fallback para a chave em si
    """
    lang = _get_locale()
    entry = STRINGS.get(key, {})
    # Tenta idioma atual, depois pt, depois a chave
    return entry.get(lang) or entry.get("pt") or key


def get_locale_name() -> str:
    """Retorna o nome completo do locale para diagnóstico."""
    try:
        return QLocale().name()
    except Exception:
        return "pt_BR"
