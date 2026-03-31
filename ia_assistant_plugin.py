import os
import re
import json
import time
import sys
import traceback
import requests
import io
import tempfile
from datetime import datetime
from pathlib import Path
from functools import partial

from qgis.PyQt.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QTextBrowser, QPushButton,
    QComboBox, QLabel, QInputDialog, QMessageBox, QDockWidget,
    QGridLayout, QCheckBox, QPlainTextEdit, QProgressBar, QHBoxLayout,
    QLineEdit, QDialog, QDialogButtonBox, QMenu, QFileDialog,
    QToolButton, QSpinBox, QSplitter, QSizePolicy, QFrame
)
from qgis.PyQt.QtCore import (
    QObject, QThread, pyqtSignal, Qt, QSettings, QEvent, QTimer,
    QCoreApplication, QLocale
)
from qgis.PyQt.QtGui import QIcon, QKeySequence, QAction, QShortcut, QPalette
from qgis.core import (
    QgsProject, QgsVectorLayer, QgsRasterLayer, QgsWkbTypes,
    QgsProviderRegistry, QgsMessageLog, QgsApplication, QgsGeometry,
    QgsFeatureRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsPointXY, QgsDistanceArea, Qgis, QgsAggregateCalculator, QgsMapLayer
)

# ── Compatibilidade Qt5 / Qt6 ─────────────────────────────────────────────────
# qgis.PyQt abstrai Qt5 e Qt6, mas algumas enumerações mudaram de namespace.
# As enumerações renomeadas são resolvidas uma única vez por getattr com
# fallback automático, sem impacto nas demais partes do código.

# QMessageBox.Yes / No — Qt5: QMessageBox.Yes  |  Qt6: QMessageBox.StandardButton.Yes
_MB_YES = getattr(QMessageBox, 'Yes',
          getattr(getattr(QMessageBox, 'StandardButton', QMessageBox), 'Yes', QMessageBox.Yes))
_MB_NO  = getattr(QMessageBox, 'No',
          getattr(getattr(QMessageBox, 'StandardButton', QMessageBox), 'No',  QMessageBox.No))

# QTextCursor.End — Qt5: QTextCursor.End  |  Qt6: QTextCursor.MoveOperation.End
def _cursor_end(cursor):
    """Move o cursor para o final do documento — compatível com Qt5 e Qt6."""
    try:
        cursor.movePosition(cursor.MoveOperation.End)     # Qt6
    except AttributeError:
        cursor.movePosition(cursor.End)                   # Qt5

# ── Importacoes de Processing com protecao total ──────────────────────────────
_PROCESSING_AVAILABLE = False
try:
    from qgis.analysis import QgsNativeAlgorithms
    from qgis import processing
    from processing.core.Processing import Processing
    _PROCESSING_AVAILABLE = True
except Exception:
    pass

# ── Sistema de internacionalizacao ───────────────────────────────────────────
try:
    from .i18n.translator import tr, get_locale_name
except ImportError:
    def tr(key):
        return key
    def get_locale_name():
        return "pt_BR"

# Inicializa o Processing com protecao (uma unica vez)
if _PROCESSING_AVAILABLE:
    try:
        Processing.initialize()
        QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())
    except Exception as _e:
        QgsMessageLog.logMessage(
            f"Aviso Processing: {str(_e)}", "LLM-GeoAssistant", Qgis.Warning
        )

# ── Bibliotecas opcionais ─────────────────────────────────────────────────────
GENAI_INSTALLED    = False
MARKDOWN_INSTALLED = False

try:
    import google.generativeai as genai
    GENAI_INSTALLED = True
except ImportError:
    genai = None
except Exception as _e:
    genai = None
    QgsMessageLog.logMessage(f"Erro ao carregar Gemini: {_e}", "LLM-GeoAssistant", Qgis.Warning)

try:
    import markdown
    MARKDOWN_INSTALLED = True
except ImportError:
    MARKDOWN_INSTALLED = False

# =========================================================
# LIMITES DE SEGURANCA
# =========================================================
MAX_CONTEXT_LENGTH     = 1_000_000
MAX_FEATURES_PER_LAYER = 1_000
MAX_RESPONSE_TIME      = 120
MAX_HTML_SIZE          = 5_000_000

# =========================================================
# RASTREADOR DE TOKENS
# =========================================================
class TokenUsageTracker:
    """Rastreia uso de tokens/requisicoes por provedor de API."""

    def __init__(self):
        self.usage_history = []
        # Limites do tier gratuito por provedor.
        # A chave é o primeiro token do nome do provedor (ex: "Gemini" de "Gemini (Google)").
        # Provedores sem tier gratuito conhecido ficam sem entrada — sem barra de quota.
        self.free_limits = {
            "Gemini": {
                "requests_per_minute": 15,
                "requests_per_day":    1500,
                "tokens_per_minute":   1_000_000,
                "tokens_per_day":      0,
                "note": "Tier gratuito do Gemini (AI Studio)"
            },
            "Groq": {
                "requests_per_minute": 30,
                "requests_per_day":    14400,
                "tokens_per_minute":   6000,
                "tokens_per_day":      0,
                "note": "Tier gratuito do Groq (varia por modelo)"
            },
            # OpenAI, DeepSeek, Mistral, Together AI e Outra/Local não têm tier
            # gratuito fixo — não exibimos barra de quota para eles.
        }

    def estimate_tokens(self, text):
        return max(0, len(text) // 4)

    def record_usage(self, api_provider, prompt_tokens, response_tokens, response_metadata=None):
        self.usage_history.append({
            'timestamp':       datetime.now(),
            'api_provider':    api_provider,
            'prompt_tokens':   prompt_tokens,
            'response_tokens': response_tokens,
            'total_tokens':    prompt_tokens + response_tokens,
            'metadata':        response_metadata or {}
        })
        self._save_to_settings()

    def get_usage_summary(self, api_provider, period='today'):
        now = datetime.now()
        if period == 'today':
            relevant = [u for u in self.usage_history
                        if u['api_provider'] == api_provider
                        and u['timestamp'].date() == now.date()]
        elif period == 'last_minute':
            relevant = [u for u in self.usage_history
                        if u['api_provider'] == api_provider
                        and (now - u['timestamp']).total_seconds() < 60]
        else:
            relevant = []
        return {
            'requests':     len(relevant),
            'total_tokens': sum(u['total_tokens'] for u in relevant),
            'period':       period
        }

    def get_limit_info(self, api_provider):
        provider_key = api_provider.split()[0]
        return self.free_limits.get(provider_key, {})

    def get_quota_status(self, api_provider):
        provider_key = api_provider.split()[0]
        limits       = self.free_limits.get(provider_key, {})
        today        = self.get_usage_summary(api_provider, 'today')
        minute       = self.get_usage_summary(api_provider, 'last_minute')

        status = {
            'provider':        provider_key,
            'today_requests':  today['requests'],
            'today_tokens':    today['total_tokens'],
            'minute_requests': minute['requests'],
            'minute_tokens':   minute['total_tokens'],
            'has_limits':      False,
            'req_day_pct':     0,
            'req_min_pct':     0,
            'tok_min_pct':     0,
            'limits':          limits,
        }
        max_rd = limits.get('requests_per_day', 0)
        max_rm = limits.get('requests_per_minute', 0)
        max_tm = limits.get('tokens_per_minute', 0)
        if max_rd > 0 or max_rm > 0:
            status['has_limits'] = True
        if max_rd > 0:
            status['req_day_pct'] = min(100, round(today['requests'] / max_rd * 100, 1))
        if max_rm > 0:
            status['req_min_pct'] = min(100, round(minute['requests'] / max_rm * 100, 1))
        if max_tm > 0:
            status['tok_min_pct'] = min(100, round(minute['total_tokens'] / max_tm * 100, 1))
        return status

    def _save_to_settings(self):
        settings = QSettings()
        recent = self.usage_history[-100:]
        serializable = []
        for r in recent:
            try:
                serializable.append({
                    'timestamp':       r['timestamp'].isoformat(),
                    'api_provider':    r['api_provider'],
                    'prompt_tokens':   r['prompt_tokens'],
                    'response_tokens': r['response_tokens'],
                    'total_tokens':    r['total_tokens']
                })
            except Exception:
                pass
        try:
            settings.setValue("IA_Assistant/usageHistory", json.dumps(serializable))
        except Exception:
            pass

    def load_from_settings(self):
        settings = QSettings()
        history_json = settings.value("IA_Assistant/usageHistory", "[]")
        try:
            for record in json.loads(history_json):
                record['timestamp'] = datetime.fromisoformat(record['timestamp'])
                self.usage_history.append(record)
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Erro ao carregar historico de uso: {e}", "LLM-GeoAssistant", Qgis.Warning
            )


# =========================================================
# WORKER PARA LISTAR MODELOS GEMINI
# =========================================================
class ListModelsWorker(QObject):
    models_ready = pyqtSignal(list)
    error        = pyqtSignal(str)

    def __init__(self, api_key):
        super().__init__()
        self.api_key = api_key

    def run(self):
        try:
            if not GENAI_INSTALLED:
                raise ImportError("Biblioteca 'google-generativeai' nao esta instalada.")
            genai.configure(api_key=self.api_key)
            available = [m.name for m in genai.list_models()
                         if 'generateContent' in m.supported_generation_methods]
            if not available:
                raise RuntimeError("Nenhum modelo compativel encontrado para esta chave.")
            self.models_ready.emit(available)
        except Exception as e:
            self.error.emit(str(e))


# =========================================================
# DIALOGO DE SELECAO DE MODELO
# =========================================================
class ModelSelectorDialog(QDialog):
    def __init__(self, api_key, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Selecionar Modelo Gemini")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        self.info_label   = QLabel("Buscando modelos disponíveis para sua chave API...")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.model_combo  = QComboBox()
        self.model_combo.setEnabled(False)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        for w in (self.info_label, self.progress_bar, self.model_combo, self.buttons):
            lay.addWidget(w)
        self.thread = QThread()
        self.worker = ListModelsWorker(api_key)
        self.worker.moveToThread(self.thread)
        self.worker.models_ready.connect(self._on_models)
        self.worker.error.connect(self._on_error)
        self.thread.started.connect(self.worker.run)
        self.thread.start()

    def _on_models(self, model_list):
        self.progress_bar.hide()
        self.info_label.setText("Escolha um modelo compatível:")
        self.model_combo.addItems(model_list)
        self.model_combo.setEnabled(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        self.thread.quit()

    def _on_error(self, msg):
        self.progress_bar.hide()
        self.info_label.setText(f"Erro ao buscar modelos: {msg}")
        self.thread.quit()

    def selected_model(self):
        return self.model_combo.currentText()


# =========================================================
# CLASSES AUXILIARES
# =========================================================
class IntentDetector:
    """Detecta intenções do usuário para adaptar o system prompt."""
    @staticmethod
    def detect_intent(prompt):
        prompt_lower = prompt.lower()
        intents = {
            'analysis':         ['analisar', 'análise', 'calcular', 'estatística', 'buffer', 'intersect'],
            'visualization':    ['visualizar', 'simbolizar', 'cor', 'estilo', 'mapa', 'legenda'],
            'data_processing':  ['processar', 'filtrar', 'selecionar', 'exportar', 'converter'],
            'spatial_query':    ['onde', 'quais', 'próximo', 'distância', 'dentro', 'fora'],
            'layer_management': ['camada', 'adicionar', 'remover', 'renomear', 'grupo'],
            'coordinate_system':['crs', 'projeção', 'transformar', 'reprojetar', 'datum'],
            'plugin_suggestion':['plugin', 'ferramenta', 'extensão', 'instalar'],
        }
        detected = [k for k, kws in intents.items()
                    if any(kw in prompt_lower for kw in kws)]
        return detected if detected else ['general']


class ConversationManager:
    """Gerencia o histórico da conversa com janela deslizante inteligente.

    Estratégia:
    - As últimas WINDOW_SIZE interações são enviadas completas (verbatim).
    - Interações anteriores são comprimidas em um resumo de poucas linhas.
    - O histórico completo é persistido em arquivo JSON no perfil do QGIS,
      sobrevivendo a fechamentos/reaberturas do QGIS (exceto troca de provedor
      ou acionamento do botão Limpar, que resetam a sessão).
    """

    WINDOW_SIZE   = 8     # interações recentes enviadas completas
    SUMMARY_LINES = 6     # linhas máximas do resumo das interações antigas
    MAX_ITEM_CHARS = 800  # truncagem por item no bloco completo

    def __init__(self):
        self.history      = []   # lista completa desta sessão
        self._history_file = self._resolve_history_path()
        self._load_from_file()

    # ── Persistência ─────────────────────────────────────────────────────────

    def _resolve_history_path(self):
        """Retorna o caminho do arquivo JSON no perfil ativo do QGIS."""
        try:
            profile_path = QgsApplication.qgisSettingsDirPath()
            history_dir  = os.path.join(profile_path, "ia_assistant")
            os.makedirs(history_dir, exist_ok=True)
            return os.path.join(history_dir, "conversation_history.json")
        except Exception:
            return os.path.join(tempfile.gettempdir(), "ia_assistant_history.json")

    def _load_from_file(self):
        """Carrega o histórico persistido da sessão anterior."""
        try:
            if os.path.exists(self._history_file):
                with open(self._history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Converte timestamps de volta para float
                self.history = data if isinstance(data, list) else []
        except Exception:
            self.history = []

    def _save_to_file(self):
        """Persiste o histórico em disco — chamado a cada nova interação."""
        try:
            with open(self._history_file, "w", encoding="utf-8") as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            QgsMessageLog.logMessage(
                f"LLM-GeoAssistant: erro ao salvar histórico: {e}", "LLM-GeoAssistant", Qgis.Warning
            )

    def clear(self):
        """Remove o histórico da memória e do arquivo JSON persistido.
        Invocado pelo botão Limpar e pela troca de provedor ou modelo."""
        self.history = []
        try:
            if os.path.exists(self._history_file):
                os.remove(self._history_file)
        except Exception:
            pass

    # ── Interface pública ─────────────────────────────────────────────────────

    def add_interaction(self, user_prompt, ai_response):
        """Registra uma nova interação e persiste em disco."""
        self.history.append({
            'timestamp': time.time(),
            'user':      user_prompt,
            'ai':        ai_response,
        })
        self._save_to_file()

    def get_context_history(self):
        """Monta o bloco de histórico para incluir no prompt.

        Estrutura:
        - Se há mais de WINDOW_SIZE itens: resumo das antigas + últimas completas
        - Se há WINDOW_SIZE ou menos: todas completas
        """
        if not self.history:
            return ""

        window   = self.history[-self.WINDOW_SIZE:]
        old_ones = self.history[:-self.WINDOW_SIZE] if len(self.history) > self.WINDOW_SIZE else []

        ctx = "\n\n=== HISTÓRICO DA CONVERSA ===\n"

        # Resumo comprimido das interações antigas
        if old_ones:
            ctx += f"\n[Resumo das {len(old_ones)} interações anteriores]\n"
            for h in old_ones[-self.SUMMARY_LINES:]:
                u_short = h['user'][:120].replace('\n', ' ')
                a_short = h['ai'][:120].replace('\n', ' ')
                ctx += f"• Usuário perguntou: {u_short}… | IA respondeu: {a_short}…\n"

        # Últimas WINDOW_SIZE interações completas
        ctx += f"\n[Últimas {len(window)} interações completas]\n"
        for i, h in enumerate(window, 1):
            u_text = h['user'][:self.MAX_ITEM_CHARS]
            a_text = h['ai'][:self.MAX_ITEM_CHARS]
            ctx += f"\n--- Interação {i} ---\nUsuário: {u_text}\nIA: {a_text}\n"

        ctx += "\n=== FIM DO HISTÓRICO ===\n"
        return ctx


# ════════════════════════════════════════════════════════════════════════════════
class ExecutionMetricsTracker:
    """Rastreia métricas de qualidade das execuções de código gerado pela IA.

    Para cada execução registra:
    - provedor e modelo utilizado
    - se havia código na resposta
    - resultado da 1ª tentativa (sucesso/erro + padrão detectado)
    - se houve auto-correção e seu resultado
    - tempo total de execução

    Os dados são persistidos em JSON separado do histórico de conversação,
    permitindo análise posterior e comparação entre provedores.
    """

    def __init__(self):
        self._metrics_file = self._resolve_path()
        self.records = self._load()

    def _resolve_path(self):
        try:
            profile_path = QgsApplication.qgisSettingsDirPath()
            d = os.path.join(profile_path, "ia_assistant")
            os.makedirs(d, exist_ok=True)
            return os.path.join(d, "execution_metrics.json")
        except Exception:
            return os.path.join(tempfile.gettempdir(), "ia_assistant_metrics.json")

    def _load(self):
        try:
            if os.path.exists(self._metrics_file):
                with open(self._metrics_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            pass
        return []

    def _save(self):
        try:
            with open(self._metrics_file, "w", encoding="utf-8") as f:
                json.dump(self.records, f, ensure_ascii=False, indent=2)
        except Exception as e:
            QgsMessageLog.logMessage(
                f"LLM-GeoAssistant: erro ao salvar métricas: {e}", "LLM-GeoAssistant", Qgis.Warning
            )

    def record(self, provider, model,
               first_attempt_ok, error_pattern,
               autocorrect_triggered, autocorrect_ok,
               exec_time_ms):
        """Regista uma execução completa com todos os metadados."""
        entry = {
            "timestamp":            datetime.now().isoformat(),
            "provider":             provider,
            "model":                model,
            "first_attempt_ok":     first_attempt_ok,
            "error_pattern":        error_pattern,        # None se sem erro
            "autocorrect_triggered":autocorrect_triggered,
            "autocorrect_ok":       autocorrect_ok,       # None se não acionado
            "exec_time_ms":         round(exec_time_ms),
        }
        self.records.append(entry)
        self._save()
        QgsMessageLog.logMessage(
            f"LLM-GeoAssistant – métrica registada: {provider} | "
            f"1ª tentativa: {'OK' if first_attempt_ok else 'ERRO'} | "
            f"autocorr: {autocorrect_triggered}",
            "LLM-GeoAssistant", Qgis.Info
        )

    def clear(self):
        self.records = []
        try:
            if os.path.exists(self._metrics_file):
                os.remove(self._metrics_file)
        except Exception:
            pass

    def summary(self):
        """Retorna um dicionário com estatísticas agregadas por provedor."""
        from collections import defaultdict
        stats = defaultdict(lambda: {
            "total": 0, "first_ok": 0, "autocorrect_triggered": 0,
            "autocorrect_ok": 0, "error_patterns": defaultdict(int),
            "avg_time_ms": 0, "_times": []
        })
        for r in self.records:
            p = r.get("provider", "?")
            s = stats[p]
            s["total"] += 1
            if r.get("first_attempt_ok"):
                s["first_ok"] += 1
            if r.get("autocorrect_triggered"):
                s["autocorrect_triggered"] += 1
                if r.get("autocorrect_ok"):
                    s["autocorrect_ok"] += 1
            ep = r.get("error_pattern")
            if ep:
                s["error_patterns"][ep] += 1
            s["_times"].append(r.get("exec_time_ms", 0))
        # Calcula médias
        for p, s in stats.items():
            if s["_times"]:
                s["avg_time_ms"] = round(sum(s["_times"]) / len(s["_times"]))
            del s["_times"]
        return dict(stats)

    def summary_text(self):
        """Retorna texto formatado das estatísticas — usado no painel de uso."""
        s = self.summary()
        if not s:
            return "Nenhuma execução de código registada ainda."
        lines = ["📊 MÉTRICAS DE EXECUÇÃO DE CÓDIGO\n" + "─"*40]
        for provider, st in s.items():
            total = st["total"]
            first_ok = st["first_ok"]
            ac_trig = st["autocorrect_triggered"]
            ac_ok   = st["autocorrect_ok"]
            pct1 = round(100 * first_ok / total) if total else 0
            pct_ac = round(100 * ac_ok / ac_trig) if ac_trig else 0
            lines.append(
                f"\n🤖 {provider}\n"
                f"  Execuções totais:        {total}\n"
                f"  Sucesso 1ª tentativa:    {first_ok}/{total} ({pct1}%)\n"
                f"  Auto-correções acionadas:{ac_trig}\n"
                f"  Auto-correções OK:       {ac_ok}/{ac_trig} ({pct_ac}%)\n"
                f"  Tempo médio execução:    {st['avg_time_ms']} ms"
            )
            if st["error_patterns"]:
                lines.append("  Padrões de erro:")
                for ep, cnt in st["error_patterns"].items():
                    lines.append(f"    • {ep}: {cnt}x")
        return "\n".join(lines)



class AnalysisTemplates:
    def __init__(self):
        self.templates = {
            'estatisticas_basicas': {
                'name': 'Estatísticas Básicas',
                'prompt': 'Analise as estatísticas básicas: mínimos, máximos, médias, distribuições e outliers.',
                'icon': '📊', 'category': 'Estatística'
            },
            'analise_espacial': {
                'name': 'Análise Espacial',
                'prompt': 'Analise padrões espaciais: distribuição geográfica, clusters, densidade e relações.',
                'icon': '🗺️', 'category': 'Espacial'
            },
            'qualidade_dados': {
                'name': 'Qualidade dos Dados',
                'prompt': 'Verifique qualidade: geometrias inválidas, valores nulos, inconsistências, duplicatas.',
                'icon': '🔍', 'category': 'Qualidade'
            },
            'sugestoes_visualizacao': {
                'name': 'Sugestões de Visualização',
                'prompt': 'Sugira visualizações eficazes: estilos, cores, símbolos, mapas temáticos.',
                'icon': '🎨', 'category': 'Visualização'
            },
            'correlacoes': {
                'name': 'Análise de Correlações',
                'prompt': 'Analise correlações entre campos. Identifique relações e dependências.',
                'icon': '🔗', 'category': 'Estatística'
            },
            'workflow_otimizacao': {
                'name': 'Otimização de Workflow',
                'prompt': 'Sugira melhorias no workflow: gargalos, processos desnecessários, automação.',
                'icon': '⚡', 'category': 'Otimização'
            }
        }

    def get_templates_by_category(self):
        cats = {}
        for key, t in self.templates.items():
            cats.setdefault(t['category'], []).append(
                {'key': key, 'name': t['name'], 'prompt': t['prompt'], 'icon': t['icon']}
            )
        return cats


class ReportExporter:
    def export_conversation(self, history, format_type, file_path):
        try:
            {'HTML': self._to_html, 'TXT': self._to_txt, 'MD': self._to_md}[format_type](history, file_path)
            return True
        except KeyError:
            raise Exception(f"Formato nao suportado: {format_type}")
        except Exception as e:
            raise Exception(f"Erro na exportacao: {e}")

    def _render_assistant_body(self, content):
        """Renderiza o conteúdo de uma mensagem do assistente para HTML.
        Usa a mesma lógica do painel de conversação: extrai blocos de código
        ANTES do markdown para evitar que comentários Python (#) virem headings."""
        import re as _re
        import html as _html_lib

        CODE_STYLE = (
            "background:#f4f4f4;font-family:Consolas,monospace;font-size:9pt;"
            "padding:10px;border-radius:4px;border-left:3px solid #2196f3;"
            "white-space:pre-wrap;word-wrap:break-word;display:block;margin:6px 0;"
        )

        code_blocks = []
        placeholder = "IA_CODE_BLOCK_{idx}_END"

        def _extract(m):
            safe     = _html_lib.escape(m.group(2))
            rendered = f"<pre style='{CODE_STYLE}'><code>{safe}</code></pre>"
            code_blocks.append(rendered)
            return placeholder.format(idx=len(code_blocks) - 1)

        text_with_placeholders = _re.sub(
            r"```(\w*)\n?(.*?)```", _extract, content, flags=_re.DOTALL
        )

        if MARKDOWN_INSTALLED:
            body = markdown.markdown(text_with_placeholders)
        else:
            escaped = _html_lib.escape(text_with_placeholders)
            body    = escaped.replace('\n\n', '<br><br>').replace('\n', '<br>')

        for idx, rendered in enumerate(code_blocks):
            body = body.replace(placeholder.format(idx=idx), rendered)

        return body

    def _to_html(self, history, file_path):
        ts = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        msgs = ""
        for msg in history:
            role = "Usuário" if msg['role'] == 'user' else "Assistente"
            css  = msg['role']
            if role == "Assistente":
                body = self._render_assistant_body(msg['content'])
            else:
                import html as _h
                body = _h.escape(msg['content']).replace('\n', '<br>')
            msgs += (f"<div class='message {css}'><strong>{role}:</strong>"
                     f"<div>{body}</div>"
                     f"<div class='timestamp'>{msg.get('timestamp','')}</div></div>\n")
        content = (f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
                   f"<title>Relatório LLM-GeoAssistant</title>"
                   f"<style>body{{font-family:Segoe UI,sans-serif;max-width:900px;margin:0 auto;"
                   f"padding:20px;background:#f5f5f5}}"
                   f".message{{background:#fff;padding:20px;margin:15px 0;border-radius:8px;"
                   f"box-shadow:0 2px 4px rgba(0,0,0,.1)}}"
                   f".user{{border-left:4px solid #667eea}}"
                   f".assistant{{border-left:4px solid #764ba2}}"
                   f".timestamp{{color:#888;font-size:.85em;margin-top:10px}}"
                   f"pre{{background:#f4f4f4;padding:15px;border-radius:5px;"
                   f"white-space:pre-wrap;word-wrap:break-word}}"
                   f"</style></head><body>"
                   f"<div style='background:linear-gradient(135deg,#667eea,#764ba2);color:white;"
                   f"padding:30px;border-radius:10px;margin-bottom:30px'>"
                   f"<h1>🤖 LLM-GeoAssistant</h1><p>Gerado em: {ts}</p></div>"
                   f"{msgs}</body></html>")
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)

    def _to_txt(self, history, file_path):
        content = (f"RELATORIO - IA ASSISTANT QGIS\n"
                   f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n{'='*50}\n\n")
        for msg in history:
            role = "USUARIO" if msg['role'] == 'user' else "ASSISTENTE"
            content += f"{role}:\n{msg['content']}\n{'-'*30}\n\n"
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)

    def _to_md(self, history, file_path):
        content = (f"# 🤖 LLM-GeoAssistant — Relatório de Sessão\n\n"
                   f"**Gerado em:** {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n\n---\n\n")
        for msg in history:
            role = "👤 Usuário" if msg['role'] == 'user' else "🤖 Assistente"
            content += f"## {role}\n\n{msg['content']}\n\n"
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)

    def _to_html_with_map(self, history, file_path, canvas):
        """Exporta conversa em HTML enriquecido com captura do canvas atual.
        A imagem é embutida como base64 — o arquivo HTML é autossuficiente,
        sem dependências externas. Resolução nativa do canvas do usuário."""
        import tempfile, base64, os as _os

        # Captura o canvas em arquivo temporário PNG
        map_b64 = ""
        try:
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
                tmp_path = tmp.name
            canvas.saveAsImage(tmp_path, None, "PNG")
            with open(tmp_path, 'rb') as f:
                map_b64 = base64.b64encode(f.read()).decode('utf-8')
            _os.unlink(tmp_path)
        except Exception as e:
            map_b64 = ""  # Se falhar, exporta sem a imagem

        ts   = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        msgs = ""
        for msg in history:
            role = "Usuário" if msg['role'] == 'user' else "Assistente"
            css  = msg['role']
            if role == "Assistente":
                body = self._render_assistant_body(msg['content'])
            else:
                import html as _h
                body = _h.escape(msg['content']).replace('\n', '<br>')
            msgs += (f"<div class='message {css}'><strong>{role}:</strong>"
                     f"<div>{body}</div>"
                     f"<div class='timestamp'>{msg.get('timestamp','')}</div></div>\n")

        # Seção do mapa — só inclui se a captura funcionou
        map_section = ""
        if map_b64:
            map_section = (
                f"<div style='margin-top:40px;padding:24px;background:#fff;"
                f"border-radius:10px;box-shadow:0 2px 4px rgba(0,0,0,.1);'>"
                f"<h2 style='color:#444;margin:0 0 16px 0;'>🗺️ Estado do Mapa</h2>"
                f"<p style='color:#888;font-size:.9em;margin:0 0 16px 0;'>"
                f"Capturado em: {ts}</p>"
                f"<img src='data:image/png;base64,{map_b64}' "
                f"style='width:100%;border-radius:6px;border:1px solid #ddd;' "
                f"alt='Canvas do QGIS'/>"
                f"</div>"
            )

        content = (
            f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>Relatório LLM-GeoAssistant QGIS</title>"
            f"<style>"
            f"body{{font-family:Segoe UI,sans-serif;max-width:960px;margin:0 auto;"
            f"padding:20px;background:#f5f5f5}}"
            f".message{{background:#fff;padding:20px;margin:15px 0;border-radius:8px;"
            f"box-shadow:0 2px 4px rgba(0,0,0,.1)}}"
            f".user{{border-left:4px solid #667eea}}"
            f".assistant{{border-left:4px solid #764ba2}}"
            f".timestamp{{color:#888;font-size:.85em;margin-top:10px}}"
            f"pre{{background:#f4f4f4;padding:15px;border-radius:5px;"
            f"white-space:pre-wrap;word-wrap:break-word}}"
            f"</style></head><body>"
            f"<div style='background:linear-gradient(135deg,#667eea,#764ba2);color:white;"
            f"padding:30px;border-radius:10px;margin-bottom:30px'>"
            f"<h1>🤖 LLM-GeoAssistant</h1>"
            f"<p>Gerado em: {ts}</p></div>"
            f"{msgs}"
            f"{map_section}"
            f"</body></html>"
        )
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)


class SmartCache:
    def __init__(self, max_size=100):
        self.cache = {}
        self.access_times = {}
        self.max_size = max_size

    def get(self, layer, ctx_type):
        key = f"{layer.name()}_{layer.dataProvider().dataSourceUri()}_{ctx_type}"
        if key in self.cache:
            self.access_times[key] = datetime.now()
            return self.cache[key]
        return None

    def set(self, layer, ctx_type, data):
        key = f"{layer.name()}_{layer.dataProvider().dataSourceUri()}_{ctx_type}"
        if len(self.cache) >= self.max_size:
            oldest = sorted(self.access_times.items(), key=lambda x: x[1])
            for k, _ in oldest[:len(oldest)//4]:
                self.cache.pop(k, None)
                self.access_times.pop(k, None)
        self.cache[key] = data
        self.access_times[key] = datetime.now()

    def clear(self):
        self.cache.clear()
        self.access_times.clear()


# ── Detecção de versão do QGIS e dicionário de compatibilidade ───────────────
def _get_qgis_version_info():
    """Retorna (version_string, major, minor) do QGIS em execução.
    Usado para incluir no contexto e selecionar o bloco de compatibilidade correto."""
    try:
        v = Qgis.QGIS_VERSION          # ex: "3.40.15-Bratislava"
        parts = v.split('.') 
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
        return v, major, minor
    except Exception:
        return "desconhecida", 3, 0


def _get_compat_block(major, minor):
    """Retorna o bloco de compatibilidade de API para a versão major do QGIS.
    Atualizar este dicionário quando uma nova versão major introduzir quebras de API."""

    # Padrões corretos para QGIS 3.x (3.16 → 3.44+)
    COMPAT_3X = """
=== COMPATIBILIDADE DE API — QGIS {major}.x ===
Use EXATAMENTE estes padrões ao gerar código Python para esta versão:

IMPORTS — USE SEMPRE qgis.PyQt, NUNCA PyQt5 diretamente:
  ✅ from qgis.PyQt.QtGui import QFont, QColor
  ✅ from qgis.PyQt.QtCore import QVariant
  ❌ NUNCA from PyQt5.QtGui import QFont   (pode falhar dependendo do ambiente)
  ❌ NUNCA from PyQt5.QtCore import QVariant

CLASSES JÁ DISPONÍVEIS SEM IMPORT (injetadas pelo plugin):
  QgsProject, QgsVectorLayer, QgsRasterLayer, QgsMapLayer, QgsGeometry,
  QgsPointXY, QgsWkbTypes, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
  QgsDistanceArea, QgsFeatureRequest, QgsField, QgsFields, QgsFeature,
  QgsExpression, QgsMessageLog, QgsApplication, Qgis, processing,
  QgsPalLayerSettings, QgsVectorLayerSimpleLabeling, QgsTextFormat,
  QgsTextBufferSettings, QgsProperty, QgsSymbol, QgsFillSymbol,
  QgsLineSymbol, QgsMarkerSymbol, QgsRendererRange, QgsGraduatedSymbolRenderer,
  QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsColor
  → Para qualquer outra classe: importe explicitamente

VERIFICAR TIPO DE CAMADA:
  ✅ layer.type() == QgsMapLayer.VectorLayer
  ✅ layer.type() == Qgis.LayerType.Vector   (3.28+)

ROTULAGEM — EXEMPLO COMPLETO E FUNCIONAL:
```python
from qgis.PyQt.QtGui import QFont, QColor
from qgis.core import (QgsPalLayerSettings, QgsVectorLayerSimpleLabeling,
                       QgsTextFormat, QgsTextBufferSettings, QgsProperty)
layer = iface.activeLayer()
# Formato do texto
fmt = QgsTextFormat()
fmt.setFont(QFont("Arial", 10))
fmt.setColor(QColor("black"))
# Buffer (opcional)
buf = QgsTextBufferSettings()
buf.setEnabled(True)
buf.setSize(0.8)
buf.setColor(QColor("white"))
fmt.setBuffer(buf)
# Configurações principais
s = QgsPalLayerSettings()
s.fieldName = "NAME"
s.enabled = True
s.placement = 0            # 0=centróide/OverPoint, 2=linha, 4=ao redor
s.scaleVisibility = True   # ATRIBUTO DIRETO, nunca s.setScaleVisibility()
s.maximumScale = 65000000  # ATRIBUTO DIRETO, nunca s.setMaximumScale()
s.minimumScale = 0
s.setFormat(fmt)
# Tamanho dinâmico via data-defined (opcional):
expr = "scale_linear(\\"area_m2\\", minimum(\\"area_m2\\"), maximum(\\"area_m2\\"), 6, 20)"
s.dataDefinedProperties().setProperty(QgsPalLayerSettings.Size,
                                      QgsProperty.fromExpression(expr))
layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
layer.setLabelsEnabled(True)
layer.triggerRepaint()
```

REGRAS CRÍTICAS DE ROTULAGEM:
  ✅ s.placement = 0            (inteiro — NUNCA Qgis.LabelPlacement.OverPoint)
  ✅ s.scaleVisibility = True   (atributo — NUNCA s.setScaleVisibility())
  ✅ s.maximumScale = 65000000  (atributo — NUNCA s.setMaximumScale())
  ✅ fmt.setSize(10)            (número — NUNCA fmt.setSize(QgsProperty(...)))
  ✅ Tamanho dinâmico: via s.dataDefinedProperties().setProperty(QgsPalLayerSettings.Size, ...)
  ❌ NUNCA format.setSize(QgsProperty.fromExpression(...))  — setSize espera número

SIMBOLOGIA CATEGORIZADA — EXEMPLO COMPLETO E FUNCIONAL:
```python
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsCategorizedSymbolRenderer, QgsRendererCategory,
                       QgsSymbol, QgsWkbTypes)
layer = iface.activeLayer()
categories = []
# QgsRendererCategory(value, symbol, label):
# o argumento value deve ser tipo Python nativo (str/int/float), não QVariant.
# Forma incorreta: QgsRendererCategory(QVariant("Brasil"), symbol, "Brasil")
# Forma correta:
for value, color, label in [("Brasil", "#ff0000", "Brasil"),
                              ("Argentina", "#0000ff", "Argentina")]:
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    symbol.setColor(QColor(color))
    categories.append(QgsRendererCategory(value, symbol, label))
renderer = QgsCategorizedSymbolRenderer("CAMPO", categories)
layer.setRenderer(renderer)
layer.triggerRepaint()
```

SIMBOLOGIA:

=== FIM DA COMPATIBILIDADE ==="""

    # Padrões corretos para QGIS 4.x (4.0+) — Qt6 nativo, APIs renovadas
    COMPAT_4X = """
=== COMPATIBILIDADE DE API — QGIS {major}.x ===
QGIS 4.x usa Qt6 nativo e renomeou várias APIs. Use EXATAMENTE:

IMPORTS — USE SEMPRE qgis.PyQt:
  ✅ from qgis.PyQt.QtGui import QFont, QColor
  ✅ from qgis.PyQt.QtCore import QVariant
  ❌ NUNCA from PyQt5.QtGui import ...  (PyQt5 não existe no Qt6)

CLASSES JÁ DISPONÍVEIS SEM IMPORT (injetadas pelo plugin):
  QgsProject, QgsVectorLayer, QgsRasterLayer, QgsMapLayer, QgsGeometry,
  QgsPalLayerSettings, QgsVectorLayerSimpleLabeling, QgsTextFormat,
  QgsTextBufferSettings, QgsProperty, QgsSymbol, Qgis, processing e demais de qgis.core

VERIFICAR TIPO DE CAMADA:
  ✅ layer.type() == Qgis.LayerType.Vector
  ❌ NUNCA QgsMapLayer.VectorLayer  (removido no 4.x)

ROTULAGEM — EXEMPLO COMPLETO E FUNCIONAL:
```python
from qgis.PyQt.QtGui import QFont, QColor
from qgis.core import (QgsPalLayerSettings, QgsVectorLayerSimpleLabeling,
                       QgsTextFormat, QgsTextBufferSettings, QgsProperty, Qgis)
layer = iface.activeLayer()
fmt = QgsTextFormat()
fmt.setFont(QFont("Arial", 10))
buf = QgsTextBufferSettings()
buf.setEnabled(True)
buf.setSize(0.8)
fmt.setBuffer(buf)
s = QgsPalLayerSettings()
s.fieldName = "NAME"
s.enabled = True
s.placement = Qgis.LabelPlacement.OverPoint
s.scaleVisibility = True
s.maximumScale = 65000000
s.setFormat(fmt)
layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
layer.setLabelsEnabled(True)
layer.triggerRepaint()
```

REGRAS CRÍTICAS:
  ✅ fmt.setSize(10)  — número, NUNCA QgsProperty
  ✅ Tamanho dinâmico: s.dataDefinedProperties().setProperty(QgsPalLayerSettings.Size, ...)
  ✅ s.scaleVisibility = True  (atributo direto)
  ✅ s.maximumScale = 65000000 (atributo direto)

ENUMERAÇÕES Qt6:
  ✅ QFrame.Shape.HLine, Qt.CursorShape.PointingHandCursor
  ✅ QDialog.DialogCode.Accepted, QMessageBox.StandardButton.Yes

=== FIM DA COMPATIBILIDADE ==="""

    if major >= 4:
        return COMPAT_4X.format(major=major)
    else:
        return COMPAT_3X.format(major=major)


# =========================================================
# API WORKER — executa em thread separada
# =========================================================
class ApiWorker(QObject):
    # finished transporta: texto da resposta, tokens do prompt, tokens da resposta.
    # Valores reais quando a API os retorna; estimativa como fallback.
    finished  = pyqtSignal(str, int, int)
    error     = pyqtSignal(str)
    progress  = pyqtSignal(int)
    cancelled = pyqtSignal()

    # System prompt unificado para todos os provedores.
    # O mesmo conteúdo é entregue a qualquer modelo — via system_instruction (Gemini)
    # ou via {"role":"system"} (OpenAI-compatível). A qualidade da resposta depende
    # do modelo escolhido pelo usuário, não do plugin.
    SYSTEM_PROMPT = """Você é um assistente especialista em QGIS e análise geoespacial, \
integrado diretamente ao QGIS via plugin. Responda sempre em português.

QUANDO RESPONDER COM TEXTO (prefira sempre esta opção):
- Conceitos GIS: SRC, projeção, topologia, formatos, metadados
- Uso da interface do QGIS: menus, painéis, ferramentas passo a passo
- Interpretação dos dados do projeto fornecidos no contexto
- Diagnósticos, recomendações e dúvidas gerais sobre cartografia e geoprocessamento
- Qualquer pergunta que você consiga responder sem precisar de código

QUANDO GERAR CÓDIGO PYTHON (bloco ```python```):
- O usuário pede explicitamente um script, automação ou processamento em lote
- A tarefa é impraticável pela interface gráfica
- A lógica exige iteração sobre muitos dados

FORMATO DE RESPOSTA:
- Seja direto e objetivo. Evite introduções desnecessárias.
- Para menus do QGIS use: Menu → Submenu → Opção
- Ao gerar código, explique em UMA frase o que ele faz antes do bloco
- Nunca gere código para perguntas conceituais ou de orientação de uso
- Quando gerar um bloco ```python```, NÃO inclua instruções de como executar
  (ex: "abra o Console Python", "cole o código", "pressione Enter") — o plugin
  fornece os controles de execução automaticamente

REGRAS PARA CÓDIGO PYTHON:
1. Já disponíveis no Console sem import: iface, QgsProject, QgsVectorLayer,
   QgsRasterLayer, QgsMapLayer, QgsGeometry, QgsPointXY, QgsWkbTypes,
   QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea,
   QgsFeatureRequest, QgsField, QgsFields, QgsFeature, QgsExpression,
   QgsMessageLog, QgsApplication, Qgis, processing (e todas as classes Qgs*)
2. Para classes Qt (QFont, QColor, QVariant, etc): use SEMPRE qgis.PyQt:
   from qgis.PyQt.QtGui import QFont, QColor
   from qgis.PyQt.QtCore import QVariant
   NUNCA use "from PyQt5..." — pode falhar dependendo do ambiente QGIS
3. Use QgsProject.instance() — NUNCA uma variável chamada "project"
4. Camada ativa: iface.activeLayer() | Todas: QgsProject.instance().mapLayers().values()
5. Código autossuficiente, sem dependências externas. Use print() para resultados.
6. Envolva tudo em try/except e imprima erros com print()

CONTEXTO ADAPTATIVO:
Quando o usuário acionar um template ou ação que não se aplique ao estado atual do
projeto (ex.: sugerir simbologia quando não há camada vetorial carregada), NÃO retorne
erro. Explique brevemente por que a ação não se aplica e ofereça uma alternativa
contextualizada com o que está disponível no projeto."""

    def __init__(self, api_provider, api_key, prompt, api_url=None, system_prompt=None):
        super().__init__()
        self.api_provider  = api_provider
        self.api_key       = api_key
        self.prompt        = prompt
        self.api_url       = api_url
        self._is_cancelled = False
        self.timeout       = 60 if "Gemini" in api_provider else 90
        # Usa system_prompt externo se fornecido; caso contrário aplica o padrão unificado.
        self.system_prompt = system_prompt if system_prompt else ApiWorker.SYSTEM_PROMPT

    def cancel(self):
        self._is_cancelled = True

    def run(self):
        try:
            if self._is_cancelled:
                self.cancelled.emit()
                return
            # Cada _call_* retorna (texto, prompt_tokens, response_tokens).
            # Tokens reais quando a API os fornece; estimativa como fallback.
            if "Gemini" in self.api_provider:
                text, p_tok, r_tok = self._call_gemini()
            elif "Claude" in self.api_provider:
                text, p_tok, r_tok = self._call_claude()
            else:
                text, p_tok, r_tok = self._call_openai_compatible()
            if not self._is_cancelled:
                self.finished.emit(text, p_tok, r_tok)
            else:
                self.cancelled.emit()
        except Exception as e:
            if not self._is_cancelled:
                self.error.emit(str(e))
            else:
                self.cancelled.emit()

    def _call_gemini(self):
        """Chama a API do Gemini via biblioteca nativa.
        Retorna (texto, prompt_tokens, response_tokens) — valores reais de usage quando disponíveis."""
        if not GENAI_INSTALLED:
            raise ImportError(
                "Biblioteca 'google-generativeai' nao instalada.\n"
                "Instale via OSGeo4W Shell: pip install google-generativeai"
            )
        model_name = QSettings().value("IA_Assistant/geminiModelName", "gemini-2.5-flash")
        try:
            genai.configure(api_key=self.api_key)
            safety_settings = [
                {"category": "HARM_CATEGORY_HARASSMENT",        "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH",       "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
            ]
            try:
                model    = genai.GenerativeModel(model_name, system_instruction=self.system_prompt)
                response = model.generate_content(self.prompt, safety_settings=safety_settings)
            except TypeError:
                # Fallback para versões antigas da biblioteca sem system_instruction
                model    = genai.GenerativeModel(model_name)
                combined = f"{self.system_prompt}\n\n{self.prompt}"
                response = model.generate_content(combined, safety_settings=safety_settings)

            text  = response.text
            p_tok = r_tok = 0
            try:
                # usage_metadata disponível em genai >= 0.5
                meta  = response.usage_metadata
                p_tok = getattr(meta, 'prompt_token_count',     0) or 0
                r_tok = getattr(meta, 'candidates_token_count', 0) or 0
            except Exception:
                pass
            # Fallback para estimativa se a API não retornou usage
            if p_tok == 0:
                p_tok = max(1, len(self.prompt) // 4)
            if r_tok == 0:
                r_tok = max(1, len(text) // 4)
            return text, p_tok, r_tok

        except Exception as e:
            err = str(e)
            if "429" in err and "quota" in err.lower():
                raise RuntimeError(f"QUOTA_EXCEEDED_ERROR: Cota do modelo '{model_name}' excedida. {e}")
            elif "not found" in err.lower() or "is not supported" in err.lower():
                raise RuntimeError(f"MODEL_NOT_FOUND_ERROR: Modelo '{model_name}' nao encontrado. {e}")
            else:
                raise RuntimeError(f"Erro no Gemini: {e}")

    def _call_claude(self):
        """Envia requisição à API da Anthropic (Claude).
        Usa o formato nativo da Anthropic — não é OpenAI-compatível.
        Retorna (texto, prompt_tokens, response_tokens) — valores reais do campo usage."""
        if self._is_cancelled:
            return "", 0, 0
        # Lê modelo da chave nomeada do provedor; fallback para alias genérico
        model_name = (QSettings().value(f"IA_Assistant/{self.api_provider}_ModelName", "") or
                      QSettings().value("IA_Assistant/localModelName", "claude-sonnet-4-6"))
        headers = {
            "Content-Type":      "application/json",
            "x-api-key":         self.api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model":      model_name,
            "max_tokens": 4096,
            "system":     self.system_prompt,
            "messages":   [{"role": "user", "content": self.prompt}],
        }
        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers=headers, json=payload, timeout=self.timeout
            )
            if resp.status_code != 200:
                err_msg = f"HTTP {resp.status_code}"
                try:
                    d = resp.json()
                    err_msg += f": {d.get('error', {}).get('message', resp.text)}"
                except Exception:
                    pass
                if resp.status_code == 401:
                    raise RuntimeError(f"Invalid API key: chave inválida ou expirada. {err_msg}")
                if resp.status_code == 429:
                    raise RuntimeError(f"QUOTA_EXCEEDED_ERROR: limite de requisições atingido. {err_msg}")
                raise RuntimeError(f"Erro no Claude: {err_msg}")

            data  = resp.json()
            # Extrai texto da resposta
            content = data.get("content", [])
            text    = content[0]["text"] if content and content[0].get("type") == "text" else str(data)
            # Tokens reais retornados pela API da Anthropic
            usage = data.get("usage", {})
            p_tok = usage.get("input_tokens",  0) or 0
            r_tok = usage.get("output_tokens", 0) or 0
            if p_tok == 0:
                p_tok = max(1, len(self.prompt) // 4)
            if r_tok == 0:
                r_tok = max(1, len(text) // 4)
            return text, p_tok, r_tok

        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"Erro no Claude: {e}")

    def _call_openai_compatible(self):
        """Envia requisição para qualquer endpoint compatível com a API OpenAI.
        Suporta OpenAI, DeepSeek, Groq, Mistral, Together AI, Ollama, LM Studio e similares.
        Retorna (texto, prompt_tokens, response_tokens) — valores reais de usage quando disponíveis."""
        if self._is_cancelled:
            return "", 0, 0
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        # Lê modelo da chave nomeada do provedor; fallback para alias genérico
        model_name = (QSettings().value(f"IA_Assistant/{self.api_provider}_ModelName", "") or
                      QSettings().value("IA_Assistant/localModelName", "llama3.1:latest"))
        payload = {
            "model":    model_name,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user",   "content": self.prompt},
            ]
        }
        def _post(verify):
            return requests.post(self.api_url, headers=headers,
                                 json=payload, timeout=self.timeout, verify=verify)
        try:
            try:
                resp = _post(True)
            except requests.exceptions.SSLError:
                QgsMessageLog.logMessage(
                    "LLM-GeoAssistant: SSL error — retrying without verification.", "LLM-GeoAssistant", Qgis.Warning
                )
                resp = _post(False)

            if resp.status_code != 200:
                err_msg = f"HTTP {resp.status_code}"
                try:
                    d = resp.json()
                    if 'error' in d and 'message' in d['error']:
                        err_msg += f": {d['error']['message']}"
                except Exception:
                    pass
                raise RuntimeError(f"Erro na API: {err_msg}")

            data = resp.json()

            # Extrai texto da resposta (formato OpenAI)
            text = ""
            if 'choices' in data and data['choices']:
                c = data['choices'][0]
                if 'message' in c and 'content' in c['message']:
                    text = c['message']['content']
            if not text and 'text' in data:
                text = data['text']
            if not text:
                text = json.dumps(data, indent=2)

            # Tokens reais do campo usage (padrão OpenAI)
            usage = data.get("usage", {})
            p_tok = usage.get("prompt_tokens",     0) or 0
            r_tok = usage.get("completion_tokens", 0) or 0
            if p_tok == 0:
                p_tok = max(1, len(self.prompt) // 4)
            if r_tok == 0:
                r_tok = max(1, len(text) // 4)
            return text, p_tok, r_tok

        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"Erro na API: {e}")


# =========================================================
# DOCK WIDGET PRINCIPAL
# =========================================================
class IAAssistantDockWidget(QDockWidget):
    def __init__(self, parent=None, iface_ref=None):
        super().__init__(tr("plugin_title"), parent)
        self.setObjectName("IAAssistantDockWidget")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea   |
            Qt.DockWidgetArea.RightDockWidgetArea  |
            Qt.DockWidgetArea.TopDockWidgetArea    |
            Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable   |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable |
            QDockWidget.DockWidgetFeature.DockWidgetClosable
        )

        self.iface                = iface_ref
        self.conversation_manager = ConversationManager()
        self.metrics_tracker     = ExecutionMetricsTracker()
        self.templates            = AnalysisTemplates()
        self.exporter             = ReportExporter()
        self.smart_cache          = SmartCache()
        self.token_tracker        = TokenUsageTracker()
        self.token_tracker.load_from_settings()

        # Estado interno
        self.current_html_size  = 0
        self.message_count      = 0
        self.last_response_code = ""
        self.attached_files     = []
        self._persistent_attachment = None   # arquivo persistente entre mensagens
        self.thread             = None
        self.worker             = None
        self.timer              = None
        self.start_time         = 0.0
        self._result_dialog     = None  # janela persistente de resultado de código

        self._setup_ui()
        self._setup_connections()
        self._load_settings()
        self._show_first_time_warning()
        self._show_welcome_message()
        self.update_suggestions()
        self.update_api_status()

        try:
            QgsProject.instance().layersAdded.connect(self.update_suggestions)
            QgsProject.instance().layersRemoved.connect(self.update_suggestions)
            iface_ref.currentLayerChanged.connect(self.update_suggestions)
            iface_ref.mapCanvas().selectionChanged.connect(self.update_suggestions)
        except Exception as e:
            QgsMessageLog.logMessage(f"Aviso ao conectar eventos: {e}", "LLM-GeoAssistant", Qgis.Warning)

    def _on_api_changed(self, _text):
        """Chamado quando o usuário troca de provedor no seletor.
        Limpa o histórico da conversa — contextos de IAs diferentes não devem misturar-se —
        e exibe a nova apresentação com o provedor selecionado."""
        try:
            self.conversation_manager.clear()
            self.conversation_view.append("<hr style='border:none;border-top:1px solid #ddd;margin:6px 0;'>")
            self._show_welcome_message()
        except Exception:
            pass

    # ── Mensagem de boas-vindas ───────────────────────────────────────────────
    def _show_welcome_message(self):
        """Renderiza a mensagem de apresentação do plugin, adaptada ao provedor
        de LLM configurado. Invocada na abertura do painel, ao limpar o histórico
        e ao trocar de provedor."""
        try:
            api      = self.api_selector.currentText()
            settings = QSettings()

            # Identifica modelo e status de configuração para cada tipo de provedor
            if "Gemini" in api:
                model     = settings.value("IA_Assistant/geminiModelName", "gemini-2.5-flash")
                ia_name   = f"Google Gemini — <code>{model}</code>"
                config_ok = bool(settings.value("IA_Assistant/geminiApiKey", ""))
            else:
                model     = settings.value("IA_Assistant/localModelName", "—")
                url       = settings.value("IA_Assistant/localApiUrl", "")
                ia_name   = f"{api} — <code>{model}</code>"
                if url:
                    from urllib.parse import urlparse
                    host    = urlparse(url).netloc or url
                    ia_name += f" @ <code>{host}</code>"
                config_ok = bool(url)

            if config_ok:
                status_line = (
                    f"<p style='margin:0 0 5px 0;'>"
                    f"Olá! Sou seu assistente de IA integrado ao QGIS, usando <b>{ia_name}</b>.</p>"
                )
            else:
                status_line = (
                    f"<p style='margin:0 0 5px 0;'>"
                    f"Olá! Sou seu assistente de IA para QGIS. "
                    f"⚠️ <b>{api} ainda não configurado</b> — clique em "
                    f"<b>Configurar API</b> para inserir sua chave.</p>"
                )

            welcome_html = f"""
<div style='
    background: linear-gradient(135deg, #e3f2fd 0%, #f3e5f5 100%);
    border-left: 4px solid #1976d2;
    border-radius: 6px;
    padding: 8px 12px;
    margin: 2px 0 6px 0;
    font-size: 9pt;
'>
{status_line}
<p style='margin:0 0 4px 0;'><b>O que posso fazer por você:</b></p>
<ul style='margin:0 0 6px 0; padding-left:16px; line-height:1.4;'>
  <li>Responder perguntas sobre <b>SRC, projeções, formatos, topologia</b> e conceitos GIS</li>
  <li>Orientar o uso de <b>menus, ferramentas e painéis</b> do QGIS passo a passo</li>
  <li>Analisar as <b>camadas carregadas no seu projeto</b> e responder com base nos seus dados</li>
  <li>Gerar <b>código Python</b> pronto para executar no Console do QGIS</li>
  <li>Sugerir <b>estilos, paletas de cor e visualizações</b> para seus mapas</li>
  <li>Ajudar com <b>análises espaciais</b>: buffer, interseção, densidades, validações e mais</li>
</ul>
<p style='margin:0; color:#555; font-size:8.5pt;'>
  💡 <b>Dica:</b> Use o combo <b>Ações</b> para sugestões do projeto atual,
  <b>Templates</b> para análises pré-definidas, ou simplesmente <b>descreva o que precisa</b>.
</p>
</div>"""

            self.conversation_view.append(welcome_html)
            self.current_html_size += len(welcome_html)
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em _show_welcome_message: {e}", "LLM-GeoAssistant", Qgis.Warning)

    # ── Ciclo de vida ─────────────────────────────────────────────────────────
    def resizeEvent(self, event):
        """Persiste a geometria do painel a cada redimensionamento, garantindo
        que o tamanho seja restaurado na próxima abertura."""
        super().resizeEvent(event)
        try:
            QSettings().setValue("IA_Assistant/dockGeometry", self.saveGeometry())
        except Exception:
            pass

    def closeEvent(self, event):
        """Ao fechar o painel, cancela requisições em andamento e limpa o estado
        temporário da UI. O histórico da conversa NÃO é apagado — persiste no
        arquivo JSON para ser restaurado na próxima abertura do plugin."""
        try:
            self.cancel_request()
            # Não limpa conversation_manager — histórico persiste entre sessões
            self.conversation_view.clear()
            self.prompt_input.clear()
            self.execute_code_button.setEnabled(False)
            self.copy_code_button.setEnabled(False)
            self.attached_files          = []
            self._persistent_attachment  = None
            self._result_dialog          = None
            self.smart_cache.clear()
            self._update_attach_btn_style()
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro no closeEvent: {e}", "LLM-GeoAssistant", Qgis.Warning)
        event.accept()
        super().closeEvent(event)

    # ── UI ────────────────────────────────────────────────────────────────────
    def _sep(self):
        s = QFrame(); s.setFrameShape(QFrame.Shape.HLine); s.setFrameShadow(QFrame.Shadow.Sunken); return s

    def _vsep(self):
        s = QFrame(); s.setFrameShape(QFrame.Shape.VLine); s.setFrameShadow(QFrame.Shadow.Sunken); return s

    def _setup_ui(self):
        mw = QWidget()
        mw.setAutoFillBackground(True)
        self.layout = QVBoxLayout(mw)
        self.layout.setContentsMargins(6, 6, 6, 6)
        self.layout.setSpacing(3)

        # ── Tokens / quota ─────────────────────────────────────────
        self.usage_label = QLabel(tr("usage_none"))
        self.usage_label.setToolTip(tr("usage_quota_tip"))
        self.usage_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usage_label.setStyleSheet(
            "QLabel{padding:4px 6px;border-radius:3px;"
            "background:#e3f2fd;border:1px solid #90caf9;color:#0d47a1;font-size:9pt;}"
        )
        self.usage_label.mousePressEvent = lambda e: self.show_usage_details()
        self.layout.addWidget(self.usage_label)

        self.quota_bar = QProgressBar()
        self.quota_bar.setRange(0, 100)
        self.quota_bar.setValue(0)
        self.quota_bar.setMaximumHeight(5)
        self.quota_bar.setTextVisible(False)
        self.quota_bar.setToolTip(tr("quota_bar_tip"))
        self.quota_bar.setVisible(False)
        self.layout.addWidget(self.quota_bar)
        self.layout.addWidget(self._sep())

        # ── Seletor de provedor de API ──────────────────────────────
        # Lista todos os provedores suportados. "Outra / Local" é a opção
        # genérica para qualquer endpoint OpenAI-compatível não listado.
        api_row = QHBoxLayout()
        api_row.addWidget(QLabel(tr("api_provider")))
        self.api_selector = QComboBox()
        self.api_selector.setToolTip(
            "Selecione o provedor de IA.\n"
            "Gemini usa a biblioteca nativa do Google.\n"
            "Os demais usam o formato OpenAI-compatível — basta configurar URL e chave."
        )
        self.api_selector.addItems([
            "Gemini (Google)",
            "Claude (Anthropic)",
            "OpenAI",
            "DeepSeek",
            "Groq",
            "Mistral",
            "Together AI",
            "Outra / Local",
        ])
        self.api_selector.currentTextChanged.connect(self.update_usage_display)
        self.api_selector.currentTextChanged.connect(self._on_api_changed)
        api_row.addWidget(self.api_selector, 1)
        self.api_key_button = QPushButton(tr("configure_api"))
        self.api_key_button.setToolTip(
            "Abre o diálogo para inserir a chave de API (e URL, para provedores externos).\n"
            "Suas credenciais são armazenadas localmente nas configurações do QGIS."
        )
        api_row.addWidget(self.api_key_button)
        self.layout.addLayout(api_row)
        self.layout.addWidget(self._sep())

        # ── Opções de dados a compartilhar com a IA ─────────────────
        # Layout compacto: 2 checkboxes por linha + spinner de amostras na 3ª linha.
        opt_grid = QGridLayout()
        opt_grid.setSpacing(4)

        self.send_metadata_checkbox = QCheckBox(tr("share_metadata"))
        self.send_metadata_checkbox.setChecked(True)
        self.send_metadata_checkbox.setToolTip(
            "Envia estrutura das camadas: nomes, tipos de campo, geometria e CRS.\n"
            "Recomendado: sempre ativo. Não contém dados sensíveis."
        )
        opt_grid.addWidget(self.send_metadata_checkbox, 0, 0)

        self.send_spatial_analysis_checkbox = QCheckBox(tr("share_spatial"))
        self.send_spatial_analysis_checkbox.setChecked(True)
        self.send_spatial_analysis_checkbox.setToolTip(
            "Inclui extensão geográfica, CRS, número de feições e relações entre camadas.\n"
            "Útil para análises espaciais contextualizadas."
        )
        opt_grid.addWidget(self.send_spatial_analysis_checkbox, 0, 1)

        self.send_data_samples_checkbox = QCheckBox(tr("share_data"))
        self.send_data_samples_checkbox.setChecked(True)   # ativo por default
        self.send_data_samples_checkbox.setToolTip(
            "Envia valores reais dos atributos das feições (amostras).\n"
            "Necessário para análises estatísticas ou perguntas sobre conteúdo dos dados.\n"
            "Use com cautela em dados sensíveis ou confidenciais."
        )
        opt_grid.addWidget(self.send_data_samples_checkbox, 1, 0)

        self.include_selected_features = QCheckBox(tr("include_selected"))
        self.include_selected_features.setChecked(True)
        self.include_selected_features.setToolTip(
            "Inclui informações sobre as feições atualmente selecionadas no mapa.\n"
            "Permite que a IA responda perguntas sobre a seleção ativa."
        )
        opt_grid.addWidget(self.include_selected_features, 1, 1)

        self.layout.addLayout(opt_grid)

        # ── Linha 3: limite de amostras (esquerda) + botão anexo (direita) ──
        sr = QHBoxLayout()
        lbl_samples = QLabel(tr("sample_limit_label"))
        lbl_samples.setToolTip(
            "Número máximo de feições enviadas por camada como amostra.\n"
            "0 = sem limite (máx. 1.000). Valores menores aceleram o envio."
        )
        sr.addWidget(lbl_samples)
        self.samples_limit_spin = QSpinBox()
        self.samples_limit_spin.setRange(0, MAX_FEATURES_PER_LAYER)
        self.samples_limit_spin.setValue(20)
        self.samples_limit_spin.setToolTip(
            "Amostras por camada enviadas à IA.\n"
            "0 = todas (máx. 1.000). Reduza para projetos com muitas feições."
        )
        sr.addWidget(self.samples_limit_spin)
        sr.addStretch()
        self.layout.addLayout(sr)
        self.layout.addWidget(self._sep())

        # ── Linha 4: sugestões contextuais dinâmicas ─────────────────
        # O combo é atualizado automaticamente com base nas camadas carregadas
        # e na seleção ativa — contextualizado ao estado real do projeto.
        sug_row = QHBoxLayout()
        lbl_sug = QLabel("Sugestões de uso:")
        lbl_sug.setToolTip(
            "Ações sugeridas automaticamente com base nas camadas e seleções do projeto atual.\n"
            "Selecione uma e clique em 'Usar' para enviá-la ao assistente."
        )
        sug_row.addWidget(lbl_sug)
        self.suggestions_combo = QComboBox()
        self.suggestions_combo.setToolTip(
            "Sugestões contextuais baseadas no projeto aberto.\n"
            "Atualizadas automaticamente ao mudar camadas ou seleção."
        )
        self.suggestions_combo.setPlaceholderText("Sugestões do projeto…")
        sug_row.addWidget(self.suggestions_combo, 1)
        self.use_suggestion_btn = QPushButton(tr("use_suggestion"))
        self.use_suggestion_btn.setToolTip(
            "Envia a sugestão selecionada como pergunta para o assistente."
        )
        sug_row.addWidget(self.use_suggestion_btn)
        self.layout.addLayout(sug_row)

        # ── Progress bar ────────────────────────────────────────────
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.layout.addWidget(self.progress_bar)

        # ── Splitter: conversa / input ──────────────────────────────
        self.main_splitter = QSplitter(Qt.Orientation.Vertical)

        self.conversation_view = QTextBrowser()
        self.conversation_view.setMinimumHeight(120)
        self.conversation_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.conversation_view.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.conversation_view.setStyleSheet(
            "QTextBrowser{font-size:10pt;padding:6px;border:1px solid #ccc;border-radius:4px;}"
        )
        self.main_splitter.addWidget(self.conversation_view)

        self.prompt_input = QPlainTextEdit()
        self.prompt_input.setPlaceholderText(tr("prompt_placeholder"))
        self.prompt_input.setMinimumHeight(60)
        self.prompt_input.setMaximumHeight(160)
        self.prompt_input.setStyleSheet(
            "QPlainTextEdit{border:1px solid #ccc;border-radius:4px;padding:6px;}"
        )
        self.main_splitter.addWidget(self.prompt_input)

        settings = QSettings()
        splitter_state = settings.value("IA_Assistant/splitterState")
        if splitter_state:
            self.main_splitter.restoreState(splitter_state)
        else:
            self.main_splitter.setStretchFactor(0, 7)
            self.main_splitter.setStretchFactor(1, 3)
        self.main_splitter.splitterMoved.connect(
            lambda: QSettings().setValue("IA_Assistant/splitterState", self.main_splitter.saveState())
        )
        self.layout.addWidget(self.main_splitter)

        # ── Botões — linha 1: ações de envio e código ───────────────
        row1 = QHBoxLayout()
        row1.setSpacing(3)

        self.send_button = QPushButton(tr("btn_send"))
        self.send_button.setDefault(True)

        self.cancel_button = QPushButton(tr("btn_cancel"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.setStyleSheet(
            "QPushButton:enabled{color:#c62828;font-weight:bold;}"
            "QPushButton:disabled{color:#aaa;}"
        )

        self.execute_code_button = QPushButton(tr("btn_execute"))
        self.execute_code_button.setEnabled(False)
        self.execute_code_button.setToolTip(tr("btn_execute_tip"))
        self.execute_code_button.setStyleSheet(
            "QPushButton:enabled{background:#2196f3;color:white;border-radius:4px;}"
        )

        self.copy_code_button = QPushButton(tr("btn_copy_code"))
        self.copy_code_button.setEnabled(False)
        self.copy_code_button.setToolTip(tr("btn_copy_tip"))

        for btn in (self.send_button, self.cancel_button,
                    self.execute_code_button, self.copy_code_button):
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row1.addWidget(btn)
        self.layout.addLayout(row1)

        # ── Botões — linha 2: anexos e gestão ───────────────────────
        row2 = QHBoxLayout()
        row2.setSpacing(3)

        # Botão de anexo (migrado da linha do spinner para cá)
        self.attach_file_btn = QPushButton()
        _sp = getattr(self.style(), 'StandardPixmap', None)
        _icon_id = getattr(_sp, 'SP_FileIcon', None) if _sp else None
        if _icon_id is None:
            _icon_id = getattr(self.style(), 'SP_FileIcon', 0)
        self.attach_file_btn.setIcon(self.style().standardIcon(_icon_id))
        self.attach_file_btn.setText(" Anexos")
        self.attach_file_btn.setToolTip(
            "Anexar arquivo ao contexto da conversa.\n"
            "Formatos: CSV, XLSX, TXT, JSON.\n"
            "O custo estimado em tokens é informado antes da confirmação.\n"
            "O arquivo pode ser mantido ativo por múltiplas mensagens."
        )

        self.clear_button = QPushButton(tr("btn_clear"))
        self.clear_button.setToolTip(tr("btn_clear_tip"))

        self.templates_button = self._create_templates_menu()
        self.export_button    = self._create_export_menu()

        for btn in (self.attach_file_btn, self.clear_button,
                    self.templates_button, self.export_button):
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row2.addWidget(btn)

        self.layout.addLayout(row2)

        # ── Status ──────────────────────────────────────────────────
        self.status_label = QLabel(tr("status_no_api"))
        self.status_label.setStyleSheet(
            "QLabel{padding:4px 6px;border-radius:3px;"
            "background:#f8d7da;border:1px solid #f5c6cb;color:#721c24;}"
        )
        self.layout.addWidget(self.status_label)

        self.setWidget(mw)
        self.setMinimumWidth(320)
        self.setMinimumHeight(380)

    def _create_templates_menu(self):
        button = QToolButton()
        button.setText(tr("btn_templates"))
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu()
        for cat, tpls in self.templates.get_templates_by_category().items():
            cm = menu.addMenu(f"📁 {cat}")
            for t in tpls:
                a = QAction(f"{t['icon']} {t['name']}", self)
                a.triggered.connect(partial(self.apply_template, t))
                cm.addAction(a)
        button.setMenu(menu)
        return button

    def _create_export_menu(self):
        button = QToolButton()
        button.setText(tr("btn_export"))
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu()
        for fmt in ['HTML', 'TXT', 'MD']:
            a = QAction(f"{tr('export_as')} {fmt}", self)
            a.triggered.connect(partial(self.export_conversation, fmt))
            menu.addAction(a)
        menu.addSeparator()
        a_map = QAction("📷 Relatório HTML + Mapa atual", self)
        a_map.setToolTip(
            "Exporta a conversa em HTML com captura do canvas atual embutida.\n"
            "O arquivo é autossuficiente — imagem incluída em base64."
        )
        a_map.triggered.connect(partial(self.export_conversation, 'HTML_MAP'))
        menu.addAction(a_map)
        menu.addSeparator()
        a_metrics = QAction("📊 Métricas de Execução (JSON)", self)
        a_metrics.setToolTip(
            "Exporta as estatísticas de qualidade das execuções de código.\n"
            "Inclui taxa de sucesso, erros detectados e comparativo entre provedores.\n"
            "Útil para pesquisadores e usuários avançados."
        )
        a_metrics.triggered.connect(self.export_metrics)
        menu.addAction(a_metrics)
        button.setMenu(menu)
        return button

    # ── Conexoes ─────────────────────────────────────────────────────────────
    def _setup_connections(self):
        self.send_button.clicked.connect(self.on_send_button_clicked)
        self.cancel_button.clicked.connect(self.cancel_request)
        self.execute_code_button.clicked.connect(self.execute_code)
        self.copy_code_button.clicked.connect(self.copy_code)
        self.use_suggestion_btn.clicked.connect(self.use_suggestion)
        self.api_key_button.clicked.connect(self.manage_api_keys)
        self.clear_button.clicked.connect(self.clear_conversation)
        self.attach_file_btn.clicked.connect(self.attach_file)
        self.prompt_input.installEventFilter(self)
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(self.on_send_button_clicked)
        QShortcut(QKeySequence("Ctrl+L"),      self).activated.connect(self.clear_conversation)
        QShortcut(QKeySequence("Ctrl+S"),      self).activated.connect(partial(self.export_conversation, 'HTML'))
        QShortcut(QKeySequence("F1"),          self).activated.connect(self.show_help)

    def _load_settings(self):
        """Restaura o provedor selecionado e as opções de dados da última sessão."""
        settings    = QSettings()
        valid_apis  = [self.api_selector.itemText(i) for i in range(self.api_selector.count())]
        saved_api   = settings.value("IA_Assistant/defaultAPI", "Gemini (Google)", type=str)
        api         = saved_api if saved_api in valid_apis else "Gemini (Google)"
        # Bloqueia o sinal temporariamente para não disparar _on_api_changed durante o carregamento
        self.api_selector.blockSignals(True)
        self.api_selector.setCurrentText(api)
        self.api_selector.blockSignals(False)
        self.samples_limit_spin.setValue(
            min(settings.value("IA_Assistant/samplesLimit", 20, type=int), MAX_FEATURES_PER_LAYER)
        )
        self.include_selected_features.setChecked(
            settings.value("IA_Assistant/includeSelected", True, type=bool)
        )

    def _show_first_time_warning(self):
        settings = QSettings()
        if not settings.value("IA_Assistant/privacyWarningShown", False, type=bool):
            QMessageBox.information(self, tr("privacy_title"), tr("privacy_msg"))
            settings.setValue("IA_Assistant/privacyWarningShown", True)

    # ── Tokens / quota ────────────────────────────────────────────────────────
    def show_usage_details(self):
        try:
            sel    = self.api_selector.currentText()
            qs     = self.token_tracker.get_quota_status(sel)
            limits = qs['limits']
            now    = datetime.now()

            today_h  = [u for u in self.token_tracker.usage_history
                        if u['api_provider'] == sel and u['timestamp'].date() == now.date()]
            min_h    = [u for u in self.token_tracker.usage_history
                        if u['api_provider'] == sel and (now - u['timestamp']).total_seconds() < 60]

            p_today  = sum(u.get('prompt_tokens', 0) for u in today_h)
            r_today  = sum(u.get('response_tokens', 0) for u in today_h)
            p_min    = sum(u.get('prompt_tokens', 0) for u in min_h)
            r_min    = sum(u.get('response_tokens', 0) for u in min_h)

            msg = f"<h3>📊 Uso da API: {sel}</h3>"
            msg += "<h4>🕐 Último minuto:</h4><ul>"
            msg += f"<li><b>Requisições:</b> {qs['minute_requests']}"
            if limits.get('requests_per_minute', 0) > 0:
                msg += f" / {limits['requests_per_minute']} ({qs['req_min_pct']}%)"
            msg += f"</li><li><b>Tokens enviados (prompt):</b> ~{p_min:,}</li>"
            msg += f"<li><b>Tokens recebidos (resposta):</b> ~{r_min:,}</li>"
            if limits.get('tokens_per_minute', 0) > 0:
                msg += f"<li><b>Limite tokens/min:</b> {limits['tokens_per_minute']:,} ({qs['tok_min_pct']}%)</li>"
            msg += "</ul><h4>📅 Hoje:</h4><ul>"
            msg += f"<li><b>Requisições:</b> {qs['today_requests']}"
            if limits.get('requests_per_day', 0) > 0:
                msg += f" / {limits['requests_per_day']:,} ({qs['req_day_pct']}%)"
            msg += (f"</li><li><b>Tokens enviados (prompt):</b> ~{p_today:,}</li>"
                    f"<li><b>Tokens recebidos (resposta):</b> ~{r_today:,}</li>"
                    f"<li><b>Total tokens hoje:</b> ~{p_today + r_today:,}</li></ul>")
            if limits.get('note'):
                msg += f"<p><i>ℹ️ {limits['note']}</i></p>"
            msg += ("<p style='color:#888;'><small>Tokens estimados (~4 chars/token). "
                    "Consulte o painel da API para valores exatos.</small></p>")
            QMessageBox.information(self, "Detalhes de Uso de Tokens", msg)
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em show_usage_details: {e}", "LLM-GeoAssistant", Qgis.Warning)

    def show_metrics(self):
        """Exibe as métricas de execução de código em janela de diálogo."""
        try:
            text = self.metrics_tracker.summary_text()
            dlg  = QDialog(self)
            dlg.setWindowTitle("📊 Métricas de Qualidade das Execuções")
            dlg.setMinimumSize(520, 400)
            lay  = QVBoxLayout(dlg)
            tb   = QPlainTextEdit()
            tb.setReadOnly(True)
            tb.setPlainText(text)
            tb.setStyleSheet("font-family: Consolas, monospace; font-size: 9pt;")
            lay.addWidget(tb)
            # Botão exportar JSON
            btn_export = QPushButton("💾 Exportar JSON")
            btn_export.clicked.connect(lambda: self._export_metrics_json())
            btn_clear  = QPushButton("🗑 Limpar métricas")
            btn_clear.clicked.connect(lambda: (self.metrics_tracker.clear(),
                                               tb.setPlainText("Métricas apagadas.")))
            btn_close  = QPushButton("Fechar")
            btn_close.clicked.connect(dlg.accept)
            hb = QHBoxLayout()
            hb.addWidget(btn_export)
            hb.addWidget(btn_clear)
            hb.addStretch()
            hb.addWidget(btn_close)
            lay.addLayout(hb)
            dlg.exec()
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em show_metrics: {e}", "LLM-GeoAssistant", Qgis.Warning)

    def _export_metrics_json(self):
        """Exporta o arquivo JSON de métricas para um caminho selecionado pelo usuário."""
        try:
            path, _ = QFileDialog.getSaveFileName(
                self, "Exportar Métricas", "ia_assistant_metrics.json",
                "JSON (*.json)"
            )
            if path:
                import shutil as _sh
                _sh.copy2(self.metrics_tracker._metrics_file, path)
                QMessageBox.information(self, "Exportar Métricas",
                                        f"Métricas exportadas para:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "Erro", str(e))

    def update_usage_display(self):
        try:
            sel = self.api_selector.currentText()
            qs  = self.token_tracker.get_quota_status(sel)
            now = datetime.now()

            if qs['today_requests'] > 0:
                today_h  = [u for u in self.token_tracker.usage_history
                            if u['api_provider'] == sel and u['timestamp'].date() == now.date()]
                p_total  = sum(u.get('prompt_tokens', 0) for u in today_h)
                r_total  = sum(u.get('response_tokens', 0) for u in today_h)
                parts    = [f"📊 {qs['today_requests']} req", f"↑{p_total:,}", f"↓{r_total:,} tok"]
                limits   = qs['limits']
                if limits.get('requests_per_day', 0) > 0:
                    parts.append(f"{qs['req_day_pct']}% quota/dia")
                self.usage_label.setText("  ·  ".join(parts))
                self.usage_label.setToolTip("Clique para ver detalhes completos de tokens e quota")

                if qs['has_limits'] and limits.get('requests_per_day', 0) > 0:
                    pct = int(qs['req_day_pct'])
                    self.quota_bar.setValue(pct)
                    self.quota_bar.setVisible(True)
                    color = "#f44336" if pct >= 90 else "#ff9800" if pct >= 70 else "#4caf50"
                    self.quota_bar.setStyleSheet(
                        f"QProgressBar{{border:none;background:#ddd;border-radius:2px;}}"
                        f"QProgressBar::chunk{{background:{color};border-radius:2px;}}"
                    )
                    self.quota_bar.setToolTip(
                        f"Quota diária: {qs['today_requests']} / {limits['requests_per_day']} req ({pct}%)"
                    )
                else:
                    self.quota_bar.setVisible(False)
            else:
                self.usage_label.setText(f"📊 {sel.split()[0]}: sem chamadas hoje  ·  clique p/ detalhes")
                self.quota_bar.setVisible(False)
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em update_usage_display: {e}", "LLM-GeoAssistant", Qgis.Warning)

    # ── Status API ────────────────────────────────────────────────────────────
    def update_api_status(self):
        """Atualiza o label de status verificando individualmente quais provedores
        estão configurados. Cada provedor tem sua própria chave no QSettings."""
        settings   = QSettings()
        configured = []

        # Gemini tem chave própria
        if settings.value("IA_Assistant/geminiApiKey", ""):
            configured.append("Gemini")

        # Provedores OpenAI-compatíveis — cada um tem sua chave nomeada
        _openai_providers = [
            "Claude (Anthropic)",
            "OpenAI",
            "DeepSeek",
            "Groq",
            "Mistral",
            "Together AI",
            "Outra / Local",
        ]
        for _p in _openai_providers:
            key = settings.value(f"IA_Assistant/{_p}_ApiUrl", "")
            if key:
                # Exibe nome curto para não poluir o label
                short = _p.split(" ")[0] if _p != "Outra / Local" else "Local"
                configured.append(short)

        if configured:
            self.status_label.setText(f"🟢 {', '.join(configured)} — API(s) configurada(s)")
            self.status_label.setStyleSheet(
                "QLabel{padding:4px 6px;border-radius:3px;"
                "background:#d4edda;border:1px solid #c3e6cb;color:#155724;font-weight:bold;}"
            )
        else:
            self.status_label.setText(tr("status_no_api"))
            self.status_label.setStyleSheet(
                "QLabel{padding:4px 6px;border-radius:3px;"
                "background:#f8d7da;border:1px solid #f5c6cb;color:#721c24;font-weight:bold;}"
            )

    # ── Configurar API ────────────────────────────────────────────────────────
    def manage_api_keys(self):
        """Diálogo de configuração de API.
        - Gemini: chave de API + ComboBox editável de modelos.
        - Demais provedores: URL + chave + ComboBox editável de modelos.
        - 'Outra / Local': todos os campos livres para qualquer endpoint OpenAI-compatível.
        - ComboBox editável: mostra os principais modelos de cada provedor mas permite
          digitar qualquer outro modelo diretamente, sem travar o usuário numa lista fixa.
        """

        # ── Catálogo de modelos por provedor ─────────────────────────────────
        # Lista curada mas NÃO exaustiva — usuário pode digitar qualquer outro.
        # Atualização: março/2026. Os IDs são os aceitos diretamente pela API de cada provedor.
        PROVIDER_MODELS = {
            "Gemini (Google)": [
                "gemini-2.5-flash",           # recomendado — melhor custo-benefício (março/2026)
                "gemini-2.5-flash-lite",       # mais leve e rápido
                "gemini-3-flash-preview",      # mais recente (preview)
                "gemini-3.1-flash-lite",       # 500 req/dia — mais generoso
                "gemini-2.5-pro",              # mais poderoso, limite baixo
                "gemini-2.0-flash",            # geração anterior
                "gemini-2.5-flash",            # geração anterior (legacy)
            ],
            "Claude (Anthropic)": [
                "claude-sonnet-4-6",           # recomendado (mais recente, março/2026)
                "claude-opus-4-6",             # mais poderoso
                "claude-haiku-4-5-20251001",   # mais rápido e econômico
                "claude-sonnet-4-5",           # geração anterior
            ],
            "OpenAI": [
                "gpt-4.1-mini",                # recomendado — melhor custo-benefício (março/2026)
                "gpt-4.1",                     # mais capaz
                "gpt-4o",                      # versão anterior capaz
                "gpt-4o-mini",                 # versão anterior econômica
                "o3-mini",                     # modelo de raciocínio
            ],
            "DeepSeek": [
                "deepseek-chat",               # recomendado — V3.2 (março/2026)
                "deepseek-reasoner",           # modo raciocínio (mais lento)
            ],
            "Groq": [
                "llama-3.3-70b-versatile",     # recomendado — substitui llama3-70b (depreciado)
                "meta-llama/llama-4-maverick-17b-128e-instruct",  # Llama 4 (mais recente)
                "meta-llama/llama-4-scout-17b-16e-instruct",      # Llama 4 leve
                "llama-3.1-8b-instant",        # mais leve/rápido
                "mixtral-8x7b-32768",          # alternativa Mistral no Groq
            ],
            "Mistral": [
                "mistral-small-latest",        # recomendado — econômico (março/2026)
                "mistral-medium-latest",       # intermediário
                "mistral-large-latest",        # mais poderoso
                "magistral-medium-latest",     # modelo de raciocínio
                "codestral-latest",            # especializado em código
            ],
            "Together AI": [
                "meta-llama/Llama-3.3-70B-Instruct-Turbo",   # recomendado (março/2026)
                "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
                "mistralai/Mixtral-8x7B-Instruct-v0.1",
                "Qwen/Qwen2.5-72B-Instruct-Turbo",
            ],
            "Outra / Local": [
                "llama3.1:latest",             # Ollama padrão
                "llama3:latest",
                "mistral:latest",
                "gemma3:latest",
                "phi4:latest",
            ],
        }

        # ── Dados por provedor: (url, placeholder_key, modelo_padrão, info_html) ──
        PROVIDER_DEFAULTS = {
            "Claude (Anthropic)": (
                "https://api.anthropic.com/v1/messages",
                "sk-ant-...",
                "claude-sonnet-4-6",
                "Obtenha sua chave em: <a href='https://console.anthropic.com/'>console.anthropic.com</a>"
            ),
            "OpenAI": (
                "https://api.openai.com/v1/chat/completions",
                "sk-...",
                "gpt-4.1-mini",
                "Obtenha sua chave em: <a href='https://platform.openai.com/api-keys'>platform.openai.com/api-keys</a>"
            ),
            "DeepSeek": (
                "https://api.deepseek.com/v1/chat/completions",
                "sk-...",
                "deepseek-chat",
                "Obtenha sua chave em: <a href='https://platform.deepseek.com/'>platform.deepseek.com</a>"
            ),
            "Groq": (
                "https://api.groq.com/openai/v1/chat/completions",
                "gsk_...",
                "llama-3.3-70b-versatile",
                "Obtenha sua chave em: <a href='https://console.groq.com/'>console.groq.com</a><br>"
                "<small>⚠️ O modelo <code>llama-3.3-70b-versatile</code> foi depreciado em maio/2025. "
                "Use <code>llama-3.3-70b-versatile</code>.</small>"
            ),
            "Mistral": (
                "https://api.mistral.ai/v1/chat/completions",
                "...",
                "mistral-small-latest",
                "Obtenha sua chave em: <a href='https://console.mistral.ai/'>console.mistral.ai</a>"
            ),
            "Together AI": (
                "https://api.together.xyz/v1/chat/completions",
                "...",
                "meta-llama/Llama-3.3-70B-Instruct-Turbo",
                "Obtenha sua chave em: <a href='https://api.together.xyz/'>api.together.xyz</a>"
            ),
            "Outra / Local": (
                "",
                "token ou vazio (sem autenticação)",
                "llama3.1:latest",
                "Qualquer servidor OpenAI-compatível.<br>"
                "<code>Ollama: http://localhost:11434/v1/chat/completions</code><br>"
                "<code>LM Studio: http://localhost:1234/v1/chat/completions</code>"
            ),
        }

        def _make_model_combo(provider_key, saved_model, default_model):
            """Cria um QComboBox editável com os modelos do provedor.
            O modelo salvo (ou padrão) aparece selecionado.
            O usuário pode escolher da lista OU digitar qualquer outro.
            """
            combo = QComboBox()
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            combo.setMinimumWidth(380)

            models = PROVIDER_MODELS.get(provider_key, [])
            combo.addItems(models)

            # Seleciona o modelo salvo ou padrão; se não estiver na lista, adiciona no topo
            current = saved_model if saved_model else default_model
            idx = combo.findText(current)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                # Modelo personalizado não está na lista — adiciona e seleciona
                combo.insertItem(0, current)
                combo.setCurrentIndex(0)

            combo.setToolTip(
                "Selecione um modelo da lista ou digite o nome exato aceito pela API.\n"
                "Você pode usar qualquer modelo além dos listados aqui."
            )
            return combo

        # ── Fallback inteligente: modelo digitado errado ──────────────────────
        def _get_model_with_fallback(combo, provider_key):
            """Retorna o modelo digitado/selecionado.
            Se estiver vazio, retorna o primeiro da lista como fallback seguro.
            Não bloqueia — sempre retorna algo válido.
            """
            text = combo.currentText().strip()
            if text:
                return text
            # Fallback: primeiro modelo da lista do provedor
            models = PROVIDER_MODELS.get(provider_key, [])
            return models[0] if models else "gemini-2.5-flash"

        try:
            if self.thread and self.thread.isRunning():
                QMessageBox.warning(
                    self, "Requisição em andamento",
                    "Cancele a requisição atual antes de alterar as configurações."
                )
                return

            settings = QSettings()
            selected = self.api_selector.currentText()
            dialog   = QDialog(self)
            dialog.setWindowTitle(f"Configurar API — {selected}")
            dialog.setMinimumWidth(500)
            lay = QVBoxLayout(dialog)
            lay.setSpacing(10)
            lay.setContentsMargins(16, 16, 16, 12)

            if "Gemini" in selected:
                # ── Gemini ───────────────────────────────────────────────────
                info = QLabel(
                    "<b>Google Gemini</b><br>"
                    "Obtenha sua chave em: <a href='https://aistudio.google.com/'>aistudio.google.com</a><br>"
                    "Tier gratuito: via Google AI Studio · sem custo financeiro com conta Google comum"
                )
                info.setTextFormat(Qt.TextFormat.RichText)
                info.setOpenExternalLinks(True)
                info.setWordWrap(True)
                info.setStyleSheet(
                    "QLabel{background:#f5f5f5;border:1px solid #ddd;"
                    "border-radius:4px;padding:8px;font-size:8.5pt;}"
                )
                lay.addWidget(info)

                lay.addWidget(QLabel("Chave de API (formato: AIza…):"))
                key_edit = QLineEdit(settings.value("IA_Assistant/geminiApiKey", "", type=str))
                key_edit.setEchoMode(QLineEdit.EchoMode.Password)
                key_edit.setPlaceholderText("AIza...")
                key_edit.setMinimumWidth(420)
                lay.addWidget(key_edit)

                show_cb = QCheckBox("Mostrar chave")
                show_cb.toggled.connect(
                    lambda c: key_edit.setEchoMode(
                        QLineEdit.EchoMode.Normal if c else QLineEdit.EchoMode.Password)
                )
                lay.addWidget(show_cb)

                lay.addWidget(QLabel("Modelo Gemini:"))
                saved_gemini_model = settings.value(
                    "IA_Assistant/geminiModelName", "gemini-2.5-flash", type=str)
                gemini_combo = _make_model_combo("Gemini (Google)", saved_gemini_model, "gemini-2.5-flash")
                lay.addWidget(gemini_combo)

                model_hint = QLabel(
                    "<small style='color:#666;'>Selecione um modelo ou digite outro. "
                    "Modelos mais recentes (março/2026): "
                    "<code>gemini-2.5-flash</code> (recomendado), "
                    "<code>gemini-3-flash-preview</code>, "
                    "<code>gemini-3.1-flash-lite</code> (500 req/dia).</small>"
                )
                model_hint.setTextFormat(Qt.TextFormat.RichText)
                model_hint.setWordWrap(True)
                lay.addWidget(model_hint)

                clear_btn = QPushButton("🗑 Remover chave salva")
                def _clear_gemini():
                    settings.remove("IA_Assistant/geminiApiKey")
                    key_edit.clear()
                    QMessageBox.information(dialog, "Chave removida",
                                            "Chave do Gemini removida com sucesso.")
                clear_btn.clicked.connect(_clear_gemini)
                lay.addWidget(clear_btn)

            else:
                # ── Provedores OpenAI-compatíveis ────────────────────────────
                defaults = PROVIDER_DEFAULTS.get(selected, PROVIDER_DEFAULTS["Outra / Local"])
                default_url, placeholder_key, default_model, info_html = defaults

                info = QLabel(info_html)
                info.setTextFormat(Qt.TextFormat.RichText)
                info.setOpenExternalLinks(True)
                info.setWordWrap(True)
                info.setStyleSheet(
                    "QLabel{background:#f5f5f5;border:1px solid #ddd;"
                    "border-radius:4px;padding:8px;font-size:8.5pt;}"
                )
                lay.addWidget(info)

                lay.addWidget(QLabel("URL do endpoint:"))
                saved_url = settings.value(f"IA_Assistant/{selected}_ApiUrl", "", type=str)
                url_edit  = QLineEdit(saved_url or default_url)
                url_edit.setPlaceholderText(default_url or "https://…/v1/chat/completions")
                url_edit.setMinimumWidth(420)
                lay.addWidget(url_edit)

                lay.addWidget(QLabel("Chave de API / Token (Bearer):"))
                saved_key  = settings.value(f"IA_Assistant/{selected}_ApiKey", "", type=str)
                token_edit = QLineEdit(saved_key)
                token_edit.setEchoMode(QLineEdit.EchoMode.Password)
                token_edit.setPlaceholderText(placeholder_key)
                lay.addWidget(token_edit)

                show_cb = QCheckBox("Mostrar chave")
                show_cb.toggled.connect(
                    lambda c: token_edit.setEchoMode(
                        QLineEdit.EchoMode.Normal if c else QLineEdit.EchoMode.Password)
                )
                lay.addWidget(show_cb)

                lay.addWidget(QLabel("Nome do modelo:"))
                saved_model  = settings.value(f"IA_Assistant/{selected}_ModelName", "", type=str)
                model_combo  = _make_model_combo(selected, saved_model, default_model)
                lay.addWidget(model_combo)

                model_hint = QLabel(
                    "<small style='color:#666;'>Selecione um modelo da lista ou digite "
                    "o nome exato aceito pela API. Se deixar vazio, o padrão "
                    f"<code>{default_model}</code> será usado.</small>"
                )
                model_hint.setTextFormat(Qt.TextFormat.RichText)
                model_hint.setWordWrap(True)
                lay.addWidget(model_hint)

            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dialog.accept)
            btns.rejected.connect(dialog.reject)
            lay.addWidget(btns)

            if dialog.exec_() == QDialog.DialogCode.Accepted:
                if "Gemini" in selected:
                    new_key   = key_edit.text().strip()
                    new_model = _get_model_with_fallback(gemini_combo, "Gemini (Google)")
                    if not new_key:
                        QMessageBox.warning(self, "Campo vazio", "Insira a chave de API do Gemini.")
                        return
                    if len(new_key) < 20:
                        QMessageBox.warning(self, "Chave inválida",
                                            "A chave parece muito curta. Verifique se copiou corretamente.")
                        return
                    settings.setValue("IA_Assistant/geminiApiKey",    new_key)
                    settings.setValue("IA_Assistant/geminiModelName", new_model)
                    settings.setValue("IA_Assistant/defaultAPI",      selected)
                    QMessageBox.information(self, "Salvo",
                        f"Configuração do Gemini salva!\nModelo: {new_model}")

                else:
                    new_url   = url_edit.text().strip()
                    new_token = token_edit.text().strip()
                    new_model = _get_model_with_fallback(model_combo, selected)
                    defaults  = PROVIDER_DEFAULTS.get(selected, PROVIDER_DEFAULTS["Outra / Local"])

                    if not new_url:
                        QMessageBox.warning(self, "Campo obrigatório",
                                            "A URL do endpoint é obrigatória.")
                        return
                    if not new_url.startswith(("http://", "https://")):
                        QMessageBox.warning(self, "URL inválida",
                                            "A URL deve começar com 'http://' ou 'https://'.")
                        return

                    settings.setValue(f"IA_Assistant/{selected}_ApiUrl",    new_url)
                    settings.setValue(f"IA_Assistant/{selected}_ApiKey",    new_token)
                    settings.setValue(f"IA_Assistant/{selected}_ModelName", new_model)
                    # Aliases para compatibilidade com on_send_button_clicked
                    settings.setValue("IA_Assistant/localApiUrl",    new_url)
                    settings.setValue("IA_Assistant/localApiToken",  new_token)
                    settings.setValue("IA_Assistant/localModelName", new_model)
                    settings.setValue("IA_Assistant/defaultAPI",     selected)
                    QMessageBox.information(self, "Salvo",
                        f"Configuração de {selected} salva!\nModelo: {new_model}")

            self.update_api_status()
            self.update_usage_display()
            self.conversation_view.append(
                "<hr style='border:none;border-top:1px solid #ddd;margin:6px 0;'>")
            self._show_welcome_message()

        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Erro ao configurar API: {e}")
            QgsMessageLog.logMessage(
                f"Erro em manage_api_keys: {e}\n{traceback.format_exc()}",
                "LLM-GeoAssistant", Qgis.Critical
            )

    # ── Envio ─────────────────────────────────────────────────────────────────
    def _prompt_configure_api(self, selected_api):
        """Exibe no chat mensagem orientando a configurar a API."""
        self.conversation_view.append(
            f"<p style='color:red;border-left:3px solid red;padding:8px;'>"
            f"❌ <b>Chave de API não configurada para {selected_api}.</b><br>"
            f"Clique no botão <b>Configurar API</b> e insira sua chave."
            f"</p>"
        )

    def eventFilter(self, obj, event):
        try:
            if obj is self.prompt_input and event.type() == QEvent.Type.KeyPress:
                if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    if not event.modifiers() or (event.modifiers() & Qt.ControlModifier):
                        self.on_send_button_clicked()
                        return True
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def on_send_button_clicked(self):
        try:
            # Proteção contra disparo duplo (Ctrl+Enter enquanto já processa)
            if self.thread and self.thread.isRunning():
                return

            settings     = QSettings()
            selected_api = self.api_selector.currentText()
            api_key      = ""
            api_url      = None

            if "Gemini" in selected_api:
                # Gemini usa biblioteca nativa — só chave de API
                api_key = settings.value("IA_Assistant/geminiApiKey", "")
                if not api_key:
                    self._prompt_configure_api(selected_api)
                    return
            elif "Claude" in selected_api:
                # Claude: URL fixa, chave na chave nomeada do provedor
                api_key = settings.value("IA_Assistant/Claude (Anthropic)_ApiKey", "")
                if not api_key:
                    # Fallback para alias genérico (compatibilidade com versões anteriores)
                    api_key = settings.value("IA_Assistant/localApiToken", "")
                api_url = "https://api.anthropic.com/v1/messages"
                if not api_key:
                    self._prompt_configure_api(selected_api)
                    return
            else:
                # Provedores OpenAI-compatíveis: lê a chave nomeada do provedor selecionado.
                # Fallback para o alias genérico (localApiUrl/Token) para compatibilidade.
                api_url = (settings.value(f"IA_Assistant/{selected_api}_ApiUrl", "") or
                           settings.value("IA_Assistant/localApiUrl", ""))
                api_key = (settings.value(f"IA_Assistant/{selected_api}_ApiKey", "") or
                           settings.value("IA_Assistant/localApiToken", ""))
                if not api_url:
                    self.conversation_view.append(
                        f"<p style='color:red;border-left:3px solid red;padding:8px;'>"
                        f"❌ <b>{selected_api} não está configurado.</b><br>"
                        f"Clique em <b>Configurar API</b>, selecione <b>{selected_api}</b> e salve."
                        f"</p>"
                    )
                    return

            user_prompt = self.prompt_input.toPlainText().strip()
            if not user_prompt:
                return

            if self.current_html_size > MAX_HTML_SIZE:
                QMessageBox.warning(self, "Memória cheia",
                                    "O histórico está muito grande. Clique em 'Limpar' para liberar memória.")
                return

            self.conversation_view.append(
                f"<p style='background:#e3f2fd;padding:8px;border-radius:5px;margin:4px 0;'>"
                f"<b>👤 Você:</b> {user_prompt}</p>"
            )
            self.conversation_view.append("<p><i>🔍 Gerando contexto do projeto...</i></p>")
            QApplication.processEvents()

            samples_limit = min(self.samples_limit_spin.value(), MAX_FEATURES_PER_LAYER)
            settings.setValue("IA_Assistant/samplesLimit",    samples_limit)
            settings.setValue("IA_Assistant/includeSelected", self.include_selected_features.isChecked())

            context = self.generate_context()
            if len(context) > MAX_CONTEXT_LENGTH:
                self.conversation_view.append(
                    "<p style='color:orange;background:#fff3cd;padding:8px;border-radius:4px;'>"
                    "⚠️ Contexto muito grande — truncado automaticamente.</p>"
                )
                context = context[:MAX_CONTEXT_LENGTH] + "\n\n[CONTEXTO TRUNCADO]"

            # Bloco explícito de configuração — a IA sabe exatamente o que está
            # disponível nesta requisição, sem precisar inferir ou assumir.
            has_metadata  = self.send_metadata_checkbox.isChecked()
            has_samples   = self.send_data_samples_checkbox.isChecked()
            has_spatial   = self.send_spatial_analysis_checkbox.isChecked()
            has_selected  = self.include_selected_features.isChecked()

            # Versão do QGIS detectada em tempo de execução — garante que a IA
            # use a API correta para a versão instalada do usuário
            _qgis_ver, _qgis_major, _qgis_minor = _get_qgis_version_info()
            _compat = _get_compat_block(_qgis_major, _qgis_minor)

            # Lista de classes QGIS disponíveis no namespace de execução —
            # gerada dinamicamente para que a IA saiba o que NÃO precisa importar
            import sys as _sys_ctx
            _qgis_core_ctx = _sys_ctx.modules.get('qgis.core')
            _qgis_gui_ctx  = _sys_ctx.modules.get('qgis.gui')
            _available = []
            for _mod in (_qgis_core_ctx, _qgis_gui_ctx):
                if _mod:
                    _available += [k for k in vars(_mod)
                                   if k.startswith('Qgs') or k in ('Qgis', 'QColor', 'QFont')]
            _available_str = ", ".join(sorted(set(_available))[:60])  # limita para não inflar o prompt

            config_block  = (
                "\n\n=== CONFIGURAÇÃO DESTA SESSÃO ===\n"
                f"• Versão do QGIS: {_qgis_ver} (major={_qgis_major})\n"
                f"• Metadados das camadas: {'ATIVADO' if has_metadata else 'DESATIVADO — não use informações de campos/tipos'}\n"
                f"• Dados/amostras das feições: {'ATIVADO — ' + str(samples_limit) + ' feições por camada' if has_samples else 'DESATIVADO — não faça referência a valores reais dos atributos'}\n"
                f"• Análise espacial: {'ATIVADO' if has_spatial else 'DESATIVADO — não use extensão/CRS/relações entre camadas'}\n"
                f"• Feições selecionadas: {'ATIVADO' if has_selected else 'DESATIVADO — ignore a seleção ativa'}\n"
                f"• Provedor de IA: {selected_api}\n"
                f"• Interações nesta sessão: {len(self.conversation_manager.history)}\n"
                f"• Classes disponíveis SEM import: iface, QgsProject, processing, {_available_str}\n"
                "=== FIM DA CONFIGURAÇÃO ===\n"
                f"{_compat}\n"
            )

            history       = self.conversation_manager.get_context_history()
            files_context = ""

            # Combina anexo persistente + anexos de uso único
            all_files = []
            if self._persistent_attachment:
                all_files.append(self._persistent_attachment)
            all_files.extend(self.attached_files)

            if all_files:
                files_context = "\n\n--- ARQUIVOS ANEXADOS ---\n"
                for f in all_files:
                    caminho = f.get('caminho', '')
                    files_context += f"\n📎 {f['nome']}"
                    if caminho:
                        caminho_norm = caminho.replace('\\', '/')
                        files_context += f"\n   Caminho completo: {caminho_norm}"
                    persist_label = " [PERSISTENTE — disponível em toda a sessão]" if f.get('persist') else ""
                    files_context += f"{persist_label}\n{f['conteudo']}\n"
                files_context += "--- FIM DOS ARQUIVOS ---\n"

            full_prompt = (
                f"{config_block}{context}{files_context}{history}"
                f"\n\n---\n\nPERGUNTA:\n{user_prompt}"
            )

            # System prompt unificado — mesmo conteúdo para todos os provedores
            system_prompt = ApiWorker.SYSTEM_PROMPT

            estimated = self.token_tracker.estimate_tokens(full_prompt)
            # Calcula tokens dos arquivos para exibição detalhada
            file_tokens = sum(f.get('tokens', 0) for f in all_files)
            token_detail = ""
            if file_tokens:
                persist_tok = self._persistent_attachment.get('tokens', 0) if self._persistent_attachment else 0
                single_tok  = sum(f.get('tokens', 0) for f in self.attached_files)
                parts = []
                if persist_tok:
                    parts.append(f"📌 {persist_tok:,} do anexo persistente")
                if single_tok:
                    parts.append(f"📎 {single_tok:,} do anexo único")
                token_detail = f" · {'; '.join(parts)}"
            self.conversation_view.append(
                f"<p><i>🤖 Consultando {selected_api}... (~{estimated:,} tokens no prompt{token_detail})</i></p>"
            )
            QApplication.processEvents()

            self.send_button.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.execute_code_button.setEnabled(False)
            self.copy_code_button.setEnabled(False)
            self.last_response_code = ""
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, 0)
            # Força a UI a renderizar o estado habilitado do botão Cancelar
            # antes de a thread iniciar — sem isso, respostas rápidas (< 1s)
            # fazem o botão piscar habilitado por frações de segundo imperceptíveis.
            QApplication.processEvents()

            self._cleanup_thread()
            self.thread = QThread()
            self.worker = ApiWorker(selected_api, api_key, full_prompt, api_url,
                                    system_prompt=system_prompt)
            self.worker.moveToThread(self.thread)
            self.thread.started.connect(self.worker.run)
            self.worker.finished.connect(self.handle_api_result)
            self.worker.finished.connect(lambda t, p, r: self.thread.quit() if self.thread else None)
            self.worker.error.connect(self.handle_api_error)
            self.worker.error.connect(lambda msg: self.thread.quit() if self.thread else None)
            self.worker.cancelled.connect(self.handle_cancellation)
            # Nota: thread.finished NÃO está conectado a _cleanup_thread aqui.
            # O cleanup é responsabilidade exclusiva dos handlers explícitos
            # (handle_api_result, handle_api_error, cancel_request, handle_cancellation).
            # Conectar thread.finished diretamente ao cleanup causava a desabilitação
            # imediata do botão Cancelar em respostas rápidas, tornando-o inacessível.
            self.thread.start()

            # Limpa apenas anexos de uso único — o anexo persistente permanece ativo
            if self.attached_files:
                self.attached_files = []
                self._update_attach_btn_style()

            self.start_time = time.time()
            self.timer = QTimer(self)
            self.timer.timeout.connect(self._check_timeout)
            self.timer.start(1000)

        except Exception as e:
            self.conversation_view.append(
                f"<p style='color:red;'><b>ERRO CRITICO:</b> {e}</p>"
            )
            self.send_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self.progress_bar.setVisible(False)
            QgsMessageLog.logMessage(
                f"Erro critico ao enviar: {e}\n{traceback.format_exc()}",
                "LLM-GeoAssistant", Qgis.Critical
            )

    def _check_timeout(self):
        try:
            elapsed = time.time() - self.start_time
            if 50 < elapsed < MAX_RESPONSE_TIME:
                self.conversation_view.append(
                    "<p style='color:orange;'>⏳ Aguardando... você pode cancelar se necessário.</p>"
                )
                self.timer.stop()
            elif elapsed >= MAX_RESPONSE_TIME:
                self.conversation_view.append(
                    "<p style='color:red;'>⏱️ Tempo limite excedido! Cancelando automaticamente.</p>"
                )
                self.cancel_request()
        except Exception:
            pass

    # ── Contexto do projeto ───────────────────────────────────────────────────
    def generate_context(self):
        try:
            project = QgsProject.instance()
            if not project:
                return "Projeto QGIS nao disponivel.\n"

            ctx = (f"CONTEXTO DO PROJETO QGIS:\n"
                   f"- Nome: {project.baseName()}\n"
                   f"- CRS: {project.crs().authid()}\n"
                   f"- Camadas: {len(project.mapLayers())}\n\n"
                   f"LISTA DE CAMADAS:\n")

            samples_limit = min(self.samples_limit_spin.value(), MAX_FEATURES_PER_LAYER)
            layer_count   = 0

            for layer_id, layer in project.mapLayers().items():
                layer_count += 1
                if layer_count > 50:
                    ctx += "\n[Mais de 50 camadas — restantes omitidas]\n"
                    break
                if not project.mapLayer(layer_id):
                    continue
                try:
                    ctx += f"\n🔹 {layer.name()} ({layer.type().name})"
                    if isinstance(layer, QgsVectorLayer):
                        ctx += f" - {QgsWkbTypes.displayString(layer.wkbType())}\n"
                        try:
                            fc = layer.featureCount()
                            ctx += f"  • Features: {fc}\n"
                        except Exception:
                            ctx += "  • Features: [nao disponivel]\n"
                            continue
                        if self.send_metadata_checkbox.isChecked():
                            ctx += "  • Campos:\n"
                            try:
                                for field in layer.fields():
                                    ctx += f"    - {field.name()} ({field.typeName()})\n"
                            except Exception as e:
                                ctx += f"    [Erro campos: {e}]\n"
                        if self.send_data_samples_checkbox.isChecked() and fc > 0:
                            lim = samples_limit if samples_limit > 0 else min(fc, MAX_FEATURES_PER_LAYER)
                            ctx += f"  • Dados ({lim} amostras):\n"
                            try:
                                for i, feat in enumerate(
                                        layer.getFeatures(QgsFeatureRequest().setLimit(lim))):
                                    if i >= lim:
                                        break
                                    ctx += f"    {i+1}. {', '.join(str(v)[:100] for v in feat.attributes())}\n"
                            except Exception as e:
                                ctx += f"    [Erro dados: {e}]\n"
                    else:
                        ctx += "\n"
                except Exception as e:
                    ctx += f" [Erro: {e}]\n"

            if self.send_spatial_analysis_checkbox.isChecked():
                try:
                    ctx += "\nANALISE ESPACIAL:\n"
                    vlayers  = [l for l in project.mapLayers().values() if isinstance(l, QgsVectorLayer)]
                    overlaps = []
                    count    = 0
                    for i, l1 in enumerate(vlayers):
                        if count >= 100:
                            ctx += "  [Limitado a 100 comparacoes]\n"
                            break
                        for j, l2 in enumerate(vlayers):
                            if i >= j or count >= 100:
                                break
                            try:
                                if l1.extent().intersects(l2.extent()):
                                    overlaps.append((l1.name(), l2.name()))
                                count += 1
                            except Exception:
                                pass
                    if overlaps:
                        ctx += f"• {len(overlaps)} pares com extensoes sobrepostas\n"
                        for pair in overlaps[:15]:
                            ctx += f"  - {pair[0]} ↔ {pair[1]}\n"
                except Exception as e:
                    ctx += f"  [Erro analise espacial: {e}]\n"

            active_layer = self.iface.activeLayer()
            if (active_layer and isinstance(active_layer, QgsVectorLayer)
                    and project.mapLayer(active_layer.id())):
                try:
                    ctx += (f"\n• CAMADA ATIVA: {active_layer.name()}\n"
                            f"  - Extensao: {active_layer.extent().toString()}\n"
                            f"  - CRS: {active_layer.crs().authid()}\n")
                    if self.include_selected_features.isChecked():
                        sel = active_layer.selectedFeatureCount()
                        if sel > 0:
                            ids = active_layer.selectedFeatureIds()
                            ctx += (f"\n🔍 FEICOES SELECIONADAS: {sel} na camada '{active_layer.name()}'\n"
                                    f"  IDs: {', '.join(map(str, ids[:20]))}"
                                    + (f" e mais {len(ids)-20}" if len(ids) > 20 else "") + "\n")
                except Exception as e:
                    ctx += f"  [Erro camada ativa: {e}]\n"

            return ctx

        except Exception as e:
            QgsMessageLog.logMessage(
                f"Erro em generate_context: {e}\n{traceback.format_exc()}",
                "LLM-GeoAssistant", Qgis.Critical
            )
            return f"ERRO ao gerar contexto: {e}\n"

    # ── Resposta da API ───────────────────────────────────────────────────────
    def handle_api_result(self, response_text, p_tok, r_tok):
        """Processa a resposta recebida da API de LLM. Os parâmetros p_tok
        e r_tok correspondem aos tokens reais retornados pela API; quando
        não disponíveis, uma estimativa é utilizada como fallback."""
        try:
            user_prompt = self.prompt_input.toPlainText().strip()
            self.conversation_manager.add_interaction(user_prompt, response_text)

            # Usa tokens reais quando disponíveis; estimativa quando não (p_tok/r_tok == 0)
            if p_tok == 0:
                p_tok = self.token_tracker.estimate_tokens(user_prompt)
            if r_tok == 0:
                r_tok = self.token_tracker.estimate_tokens(response_text)
            self.token_tracker.record_usage(self.api_selector.currentText(), p_tok, r_tok)
            self.update_usage_display()

            # ── Renderização da resposta ──────────────────────────────
            # Estratégia: extrai blocos de código ANTES de processar markdown,
            # evitando que comentários Python (#) sejam convertidos em headings HTML.
            # Os blocos são recolocados depois, renderizados como <pre><code>.

            CODE_STYLE = (
                "background:#f4f4f4;font-family:Consolas,monospace;font-size:9pt;"
                "padding:10px;border-radius:4px;border-left:3px solid #2196f3;"
                "white-space:pre-wrap;word-wrap:break-word;display:block;margin:6px 0;"
            )

            # Extrai todos os blocos ```...``` e substitui por placeholders únicos
            code_blocks   = []
            placeholder   = "IA_CODE_BLOCK_{idx}_END"

            def _extract_block(m):
                lang    = m.group(1).strip() if m.group(1) else ""
                content = m.group(2)
                import html as _html_lib
                safe    = _html_lib.escape(content)
                rendered = (
                    f"<pre style='{CODE_STYLE}'>"
                    f"<code>{safe}</code></pre>"
                )
                code_blocks.append(rendered)
                return placeholder.format(idx=len(code_blocks) - 1)

            # Captura blocos com ou sem linguagem especificada: ```python ... ``` ou ``` ... ```
            text_with_placeholders = re.sub(
                r"```(\w*)\n?(.*?)```",
                _extract_block,
                response_text,
                flags=re.DOTALL
            )

            # Processa o texto restante (sem código) com markdown ou fallback manual
            if MARKDOWN_INSTALLED:
                # CSS inline para normalizar tamanhos de heading gerados pelo markdown —
                # sem isso o QTextBrowser renderiza h1/h2 com fontes enormes
                md_html = markdown.markdown(text_with_placeholders)
                # Normaliza headings para tamanho legível no painel
                for tag, size in [('h1', '11pt'), ('h2', '10.5pt'), ('h3', '10pt'),
                                   ('h4', '9.5pt'), ('h5', '9pt'), ('h6', '9pt')]:
                    md_html = md_html.replace(
                        f'<{tag}>',
                        f'<{tag} style="font-size:{size};margin:4px 0;">'
                    )
                html_body = md_html
            else:
                # Fallback sem biblioteca markdown
                escaped = text_with_placeholders
                escaped = escaped.replace('\n\n', '<br><br>').replace('\n', '<br>')
                html_body = escaped

            # Recoloca os blocos de código no lugar dos placeholders
            for idx, rendered in enumerate(code_blocks):
                html_body = html_body.replace(placeholder.format(idx=idx), rendered)

            response_html = (
                f"<div style='background:#f1f8e9;padding:10px;border-radius:5px;"
                f"margin:4px 0;border-left:3px solid #4caf50;font-size:9.5pt;"
                f"font-family:Segoe UI,Arial,sans-serif;'>"
                f"<b>🤖 Assistente:</b><br>{html_body}</div>"
            )

            self.current_html_size += len(response_html)
            self.message_count     += 1
            self.conversation_view.append(response_html)
            self.prompt_input.clear()

            if self.current_html_size > MAX_HTML_SIZE * 0.8:
                self.conversation_view.append(
                    "<p style='color:orange;background:#fff3cd;padding:6px;border-radius:4px;'>"
                    "⚠️ Histórico grande. Use 'Limpar' para liberar memória.</p>"
                )

            matches = re.findall(r"```python\s+(.*?)\s*```", response_text, re.DOTALL)
            if matches:
                self.last_response_code = matches[0].strip()
                self.execute_code_button.setEnabled(True)
                self.copy_code_button.setEnabled(True)
                self.conversation_view.append(
                    "<p style='background:#fff3cd;padding:8px;border-radius:4px;"
                    "border-left:3px solid #ff9800;'>"
                    "💻 <b>Código Python detectado!</b> "
                    "Use <b>▶ Executar Código</b> para aplicar diretamente "
                    "(o resultado aparece em uma janela) ou "
                    "<b>📋 Copiar Código</b> para usar no Console Python do QGIS — "
                    "recomendado para usuários avançados que queiram inspecionar variáveis, "
                    "ajustar parâmetros ou encadear comandos manualmente."
                    "</p>"
                )

        except Exception as e:
            self.conversation_view.append(
                f"<p style='color:red;'><b>ERRO ao processar resposta:</b> {e}</p>"
            )
            QgsMessageLog.logMessage(
                f"Erro em handle_api_result: {e}\n{traceback.format_exc()}",
                "LLM-GeoAssistant", Qgis.Warning
            )
        finally:
            self._cleanup_thread()
            self.progress_bar.setVisible(False)
            self.update_suggestions()
            if self.timer and self.timer.isActive():
                self.timer.stop()

    def handle_api_error(self, error_message):
        try:
            settings = QSettings()
            if "MODEL_NOT_FOUND_ERROR" in error_message or "QUOTA_EXCEEDED_ERROR" in error_message:
                api_key = settings.value("IA_Assistant/geminiApiKey", "")
                if not api_key:
                    QMessageBox.warning(self, "Chave Ausente",
                                        "Configure sua chave Gemini primeiro.")
                    return
                dlg = ModelSelectorDialog(api_key, self)
                if "QUOTA_EXCEEDED_ERROR" in error_message:
                    dlg.info_label.setText(
                        "⚠️ COTA EXCEDIDA para o modelo atual.\n\n"
                        "Você atingiu o limite de requisições gratuitas.\n"
                        "Selecione um modelo alternativo ou aguarde:"
                    )
                else:
                    dlg.info_label.setText("Modelo não encontrado. Selecione outro:")
                if dlg.exec_() == QDialog.DialogCode.Accepted:
                    settings.setValue("IA_Assistant/geminiModelName", dlg.selected_model())
                    QMessageBox.information(self, "Modelo Atualizado",
                                            "Modelo atualizado. Envie a pergunta novamente.")
                return

            msg = error_message

            if "Insufficient Balance" in error_message or "Saldo insuficiente" in error_message:
                msg = ("❌ Saldo insuficiente na API.<br>"
                       "💡 Recarregue sua conta no painel do provedor.")

            elif "Invalid API key" in error_message or "API key" in error_message:
                msg = ("❌ Chave de API inválida ou expirada.<br>"
                       "💡 Verifique em 'Configurar API' e gere uma nova se necessário.<br>"
                       f"<small>Erro: {error_message}</small>")

            elif "timeout" in error_message.lower() or "timed out" in error_message.lower():
                msg = ("⏱️ Tempo de resposta esgotado.<br>"
                       "💡 Tente novamente, simplifique a pergunta ou reduza os dados compartilhados.")

            elif "Connection" in error_message or "Network" in error_message:
                msg = ("🌐 Erro de conexão.<br>"
                       "💡 Verifique sua internet, a URL da API e se há firewall bloqueando.<br>"
                       f"<small>Erro: {error_message}</small>")

            elif ("nao instalada" in error_message or "não está instalada" in error_message
                  or "not installed" in error_message.lower() or "ImportError" in error_message):
                pkg_map = {
                    "google-generativeai": (
                        "google-generativeai",
                        "python -m pip install google-generativeai"
                    ),
                    "openai": (
                        "openai",
                        "python -m pip install openai"
                    ),
                }
                pkg_name, install_cmd = "dependência", "python -m pip install &lt;pacote&gt;"
                for key, (name, cmd) in pkg_map.items():
                    if key in error_message:
                        pkg_name, install_cmd = name, cmd
                        break
                msg = (
                    f"📦 <b>Biblioteca Python ausente: <code>{pkg_name}</code></b><br><br>"
                    f"Abra o <b>OSGeo4W Shell</b> (como administrador) e execute:<br>"
                    f"<code style='background:#222;color:#fff;padding:4px 8px;border-radius:3px;'>"
                    f"{install_cmd}</code><br><br>"
                    f"Ou no <b>Console Python do QGIS</b>:<br>"
                    f"<code style='background:#222;color:#fff;padding:4px 8px;border-radius:3px;'>"
                    f"import subprocess, sys; subprocess.run([sys.executable, '-m', 'pip', 'install', '{pkg_name}'])"
                    f"</code><br><br>"
                    f"Após instalar, <b>reinicie o QGIS</b>."
                )
            else:
                msg = f"❌ Erro na API: {error_message}"

            self.conversation_view.append(
                f"<p style='color:red;border-left:3px solid red;background:#ffebee;padding:10px;border-radius:5px;'>{msg}</p>"
            )
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Erro em handle_api_error: {e}", "LLM-GeoAssistant", Qgis.Critical
            )
            self.conversation_view.append(
                f"<p style='color:red;'><b>ERRO:</b> {error_message}</p>"
            )
        finally:
            self._cleanup_thread()
            self.progress_bar.setVisible(False)
            self.update_suggestions()
            if self.timer and self.timer.isActive():
                self.timer.stop()

    def cancel_request(self):
        try:
            if self.worker:
                self.worker.cancel()
            if self.timer and self.timer.isActive():
                self.timer.stop()
            # Não chamar wait() — apenas quit() para sair do loop sem bloquear o main thread.
            # O sinal thread.finished → _cleanup_thread cuidará do resto de forma assíncrona.
            if self.thread and self.thread.isRunning():
                self.thread.quit()
            # Restaura a UI imediatamente, sem esperar a thread terminar
            self.send_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self.progress_bar.setVisible(False)
            self.conversation_view.append(
                "<p style='color:orange;'>🚫 Solicitação cancelada.</p>"
            )
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em cancel_request: {e}", "LLM-GeoAssistant", Qgis.Warning)
            self.send_button.setEnabled(True)
            self.cancel_button.setEnabled(False)
            self.progress_bar.setVisible(False)

    def handle_cancellation(self):
        try:
            self.conversation_view.append("<p style='color:orange;'>Operação cancelada.</p>")
            self._cleanup_thread()
        except Exception:
            pass

    def _cleanup_thread(self):
        try:
            if self.thread:
                if self.thread.isRunning():
                    # O método wait() não é utilizado na thread principal, pois
                    # bloquearia o QGIS durante operações de I/O de rede.
                    # A finalização assíncrona é realizada por quit() e deleteLater().
                    self.thread.quit()
                try:
                    self.thread.deleteLater()
                except Exception:
                    pass
                self.thread = None
            if self.worker:
                try:
                    self.worker.deleteLater()
                except Exception:
                    pass
                self.worker = None
        except Exception:
            pass
        finally:
            try:
                self.send_button.setEnabled(True)
                # Só desabilita o Cancelar se não há thread ativa —
                # evita que o cleanup preventivo (chamado antes de criar a nova thread)
                # anule o setEnabled(True) feito logo antes de thread.start().
                if not self.thread:
                    self.cancel_button.setEnabled(False)
                self.progress_bar.setVisible(False)
            except Exception:
                pass

    # ── Executar código gerado pela IA ────────────────────────────────────────
    def execute_code(self):
        """Executa o código Python gerado pela IA via exec() direto no ambiente do QGIS.

        Fluxo:
          1. exec() direto com captura de stdout/stderr → resultado na janela
          2. Se houver erro de runtime: auto-correção automática via IA (1 tentativa)
          3. Se tudo falhar: mensagem orientativa contextualizada no painel de conversação

        Os métodos _exec_via_console_editor e _exec_via_temp_file são mantidos como
        utilitários privados para uso futuro (ex: preferência "modo avançado"), mas
        não são chamados automaticamente — o console Python nunca abre sem o usuário pedir.
        """
        if not self.last_response_code:
            return

        code = self.last_response_code.strip()

        try:
            self._exec_with_result_dialog(code)
        except Exception as e1:
            # Falha inesperada no próprio exec() (não erro do código do usuário —
            # esses são capturados internamente). Registra e orienta o usuário.
            QgsMessageLog.logMessage(
                f"LLM-GeoAssistant – exec direto falhou inesperadamente: {e1}",
                "LLM-GeoAssistant", Qgis.Warning
            )
            self._show_exec_failure_message(str(e1))

    def _exec_with_result_dialog(self, code):
        """Camada 1: executa o código via exec() usando o namespace real do QGIS.

        Usa sys.modules para pegar qgis.core já carregado — garante que
        QgsProject.instance() e todos os singletons sejam os mesmos objetos
        que o Console Python do QGIS usaria. Captura stdout/stderr e exibe
        resultado em QDialog não-modal. Nunca propaga exceções para o plugin."""
        import io  as _io
        import sys as _sys

        # sys.modules garante o mesmo módulo já carregado pelo QGIS — mesmo
        # singleton, mesma instância de QgsProject, mesmas unidades de CRS.
        _qgis_core = _sys.modules.get('qgis.core')
        if _qgis_core is None:
            # Fallback: importa normalmente se por alguma razão não estiver carregado
            import qgis.core as _qgis_core  # noqa

        import builtins as _builtins
        exec_globals = {
            '__name__':     '__main__',
            '__builtins__': _builtins,   # print() e demais built-ins disponíveis
            'iface':        self.iface,
        }

        # Injeta TODAS as classes de qgis.core — equivalente ao que o Console Python
        # do QGIS faz internamente. Evita erros do tipo "XYZ is not defined" para
        # qualquer classe de qgis.core que o código gerado pela IA possa usar.
        try:
            exec_globals.update({
                k: v for k, v in vars(_qgis_core).items()
                if not k.startswith('__')
            })
        except Exception:
            pass

        # Injeta também qgis.gui se disponível (QgsMapCanvas, QgisInterface, etc.)
        _qgis_gui = _sys.modules.get('qgis.gui')
        if _qgis_gui is not None:
            try:
                exec_globals.update({
                    k: v for k, v in vars(_qgis_gui).items()
                    if not k.startswith('__') and k not in exec_globals
                })
            except Exception:
                pass

        # processing via sys.modules — evita reimport
        _proc = _sys.modules.get('processing')
        if _proc is not None:
            exec_globals['processing'] = _proc

        # Captura stdout/stderr — restaurados no finally mesmo que haja erro.
        # Salvamos também __stdout__ e __stderr__ porque o Console Python do QGIS
        # os usa como referência para saber se está "ocupado". Se não forem
        # restaurados corretamente, o botão Run do console fica desabilitado.
        _stdout_buf   = _io.StringIO()
        _stderr_buf   = _io.StringIO()
        _orig_stdout  = _sys.stdout
        _orig_stderr  = _sys.stderr
        _orig_dout    = getattr(_sys, '__stdout__', None)
        _orig_derr    = getattr(_sys, '__stderr__', None)
        success       = True
        error_text    = ""

        _exec_start_time = time.time()
        try:
            _sys.stdout = _stdout_buf
            _sys.stderr = _stderr_buf
            exec(compile(code, "<ia_assistant>", "exec"), exec_globals)  # noqa: S102
        except Exception as _exec_err:
            success    = False
            error_text = f"{type(_exec_err).__name__}: {_exec_err}"
        finally:
            # Restauração completa — garante que o Console Python volta ao estado normal
            _sys.stdout = _orig_stdout
            _sys.stderr = _orig_stderr
            try:
                if _orig_dout is not None:
                    _sys.__stdout__ = _orig_dout
                if _orig_derr is not None:
                    _sys.__stderr__ = _orig_derr
            except Exception:
                pass

        _exec_end_time = time.time()
        output  = _stdout_buf.getvalue()
        err_out = _stderr_buf.getvalue()

        # Detecta erros impressos via print() dentro do try/except do código gerado.
        # Quando o código captura sua própria exceção e imprime com print(), o exec()
        # termina sem lançar exceção — mas o resultado é um erro para o usuário.
        # Padrões verificados na saída capturada (case-insensitive):
        _ERROR_PATTERNS = (
            "erro", "error", "traceback", "exception",
            "falhou", "failed", "não foi possível", "nao foi possivel",
            "unexpected type", "overloaded call", "member of enum",
            "is not defined", "has no attribute", "cannot ", "invalid ",
        )
        if success and output:
            _out_lower = output.lower()
            if any(p in _out_lower for p in _ERROR_PATTERNS):
                success    = False
                error_text = output.strip()

        # Monta conteúdo da janela de resultado
        if success:
            if output or err_out:
                result_title = "✅ Resultado do Código"
                result_body  = output
                if err_out:
                    result_body += f"\n[stderr]\n{err_out}"
                has_error = False
            else:
                result_title = "✅ Código Executado"
                result_body  = (
                    "O código foi executado com sucesso.\n\n"
                    "Nenhuma saída de texto foi gerada — o resultado é visual.\n"
                    "Verifique o mapa ou a lista de camadas."
                )
                has_error = False
        else:
            result_title = "❌ Erro na Execução"
            result_body  = f"O código gerou um erro:\n\n{error_text}\n"
            if output and output.strip() != error_text:
                result_body += f"\nSaída antes do erro:\n{output}"
            has_error = True

        self._show_code_result_dialog(result_title, result_body, has_error)

        # ── Regista métricas de execução ──────────────────────────────────────
        try:
            _settings    = QSettings()
            _sel_api     = self.api_selector.currentText()
            _model_key   = (
                _settings.value("IA_Assistant/geminiModelName", "gemini-2.5-flash")
                if "Gemini" in _sel_api else
                _settings.value(f"IA_Assistant/{_sel_api}_ModelName", _sel_api)
            )
            self.metrics_tracker.record(
                provider             = _sel_api,
                model                = _model_key,
                first_attempt_ok     = not has_error,
                error_pattern        = (error_text[:80] if has_error else None),
                autocorrect_triggered= has_error,
                autocorrect_ok       = None,   # preenchido após auto-correcção
                exec_time_ms         = (_exec_end_time - _exec_start_time) * 1000,
            )
        except Exception as _me:
            QgsMessageLog.logMessage(f"LLM-GeoAssistant: erro ao registar métrica: {_me}",
                                     "LLM-GeoAssistant", Qgis.Warning)

        # Registra no chat e, se houver erro, dispara auto-correção
        if has_error:
            # Aviso na janela de resultados ANTES da chamada à API —
            # o usuário vê o feedback imediato e não tenta interromper o processo
            self._show_code_result_dialog(
                "⏳ Corrigindo automaticamente...",
                "O assistente identificou o erro e está consultando a IA para corrigi-lo.\n\n"
                "Aguarde alguns segundos — o código corrigido será executado automaticamente.\n\n"
                "Não feche esta janela nem clique em 'Executar Código' novamente.",
                False
            )
            QApplication.processEvents()

            self.conversation_view.append(
                f"<p style='background:#ffebee;padding:6px;border-radius:4px;"
                f"border-left:3px solid #f44336;'>"
                f"❌ Erro na execução: <code>{error_text[:120]}</code><br>"
                f"<small>🔄 Consultando a IA para correção automática...</small></p>"
            )
            QApplication.processEvents()
            # Auto-correção: envia o erro à IA para uma única tentativa de correção
            self._auto_correct_code(code, error_text)
        else:
            self.conversation_view.append(
                "<p style='color:#888;font-size:8.5pt;padding:2px 6px;'>"
                "▶ Código executado — resultado na janela.</p>"
            )

    def _show_code_result_dialog(self, title, body, has_error=False):
        """Exibe ou reutiliza a janela persistente de resultado de código.

        Comportamento:
        - Primeira execução: cria a janela e exibe o resultado
        - Execuções seguintes: acrescenta o resultado na mesma janela (não abre nova)
        - Ao fechar a janela: `self._result_dialog` é zerado; próxima execução cria nova
        - Botão Limpar: apaga o conteúdo acumulado sem fechar
        - Não-modal: o usuário pode trocar seleção no mapa e executar novamente
          sem precisar fechar a janela
        """
        from datetime import datetime as _dt

        # Monta entrada com separador de horário
        timestamp  = _dt.now().strftime("%H:%M:%S")
        separator  = f"\n{'─' * 45}\n"
        entry      = f"{separator}  {timestamp}  {'❌ ERRO' if has_error else '✅'}\n{separator}\n{body}\n"

        # Cria janela apenas se não existir ou tiver sido fechada
        if self._result_dialog is None or not self._result_dialog.isVisible():
            dlg = QDialog(self)
            dlg.setWindowTitle("📋 Resultados da Execução de Código")
            dlg.setMinimumSize(540, 380)
            # WA_DeleteOnClose + destroyed → zera self._result_dialog ao fechar
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dlg.destroyed.connect(lambda: setattr(self, '_result_dialog', None))

            lay = QVBoxLayout(dlg)
            lay.setSpacing(4)

            # Área de texto acumulativa
            txt = QPlainTextEdit()
            txt.setReadOnly(True)
            txt.setStyleSheet(
                "QPlainTextEdit{"
                "font-family:Consolas,monospace;font-size:9pt;padding:8px;"
                "background:#fafafa;border:1px solid #ccc;border-radius:4px;}"
            )
            txt.setObjectName("result_text")
            lay.addWidget(txt)

            # Botões
            btn_row = QHBoxLayout()
            clear_btn = QPushButton("🗑 Limpar")
            clear_btn.setToolTip("Apaga o histórico acumulado sem fechar a janela.")
            copy_btn  = QPushButton("📋 Copiar tudo")
            copy_btn.setToolTip("Copia todo o conteúdo exibido para a área de transferência.")
            close_btn = QPushButton("Fechar")
            close_btn.setDefault(True)

            clear_btn.clicked.connect(lambda: txt.clear())
            copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(txt.toPlainText()))
            close_btn.clicked.connect(dlg.close)

            btn_row.addWidget(clear_btn)
            btn_row.addWidget(copy_btn)
            btn_row.addStretch()
            btn_row.addWidget(close_btn)
            lay.addLayout(btn_row)

            self._result_dialog = dlg
            dlg.show()
        
        # Acrescenta o novo resultado na área de texto existente
        txt_widget = self._result_dialog.findChild(QPlainTextEdit, "result_text")
        if txt_widget:
            txt_widget.appendPlainText(entry)
            # Rola automaticamente para o final para mostrar o resultado mais recente
            _cur = txt_widget.textCursor()
            _cursor_end(_cur)
            txt_widget.setTextCursor(_cur)

        # Traz a janela para frente se estava em segundo plano
        self._result_dialog.raise_()
        self._result_dialog.activateWindow()

    def _auto_correct_code(self, original_code, error_text):
        """Envia o código com erro à IA para uma única tentativa de auto-correção.

        Comportamento:
        - Monta um prompt com o código original + traceback
        - Envia à API de forma síncrona (via requests direto, sem nova thread)
        - Se a IA gerar código corrigido, executa automaticamente
        - Apenas UMA tentativa — sem risco de loop infinito
        - Se falhar por qualquer razão, registra no chat sem propagar exceções
        """
        try:
            settings     = QSettings()
            selected_api = self.api_selector.currentText()
            _qgis_ver, _qgis_major, _qgis_minor = _get_qgis_version_info()
            _compat = _get_compat_block(_qgis_major, _qgis_minor)

            correction_prompt = (
                f"O código abaixo foi executado no QGIS {_qgis_ver} e gerou um erro.\n"
                f"Corrija-o para que funcione nesta versão. Retorne APENAS o bloco "
                f"```python``` corrigido, sem explicações adicionais.\n\n"
                f"ERRO:\n{error_text}\n\n"
                f"CÓDIGO ORIGINAL:\n```python\n{original_code}\n```\n\n"
                f"{_compat}"
            )

            # Chama a API de forma síncrona — reutiliza a mesma lógica do worker
            # mas sem thread para manter o fluxo simples e controlado
            api_key = ""
            api_url = None

            if "Gemini" in selected_api:
                api_key = settings.value("IA_Assistant/geminiApiKey", "")
                if not api_key:
                    self._show_exec_failure_message()
                    return
            elif "Claude" in selected_api:
                api_key = settings.value("IA_Assistant/Claude (Anthropic)_ApiKey", "") or \
                          settings.value("IA_Assistant/localApiToken", "")
                api_url = "https://api.anthropic.com/v1/messages"
                if not api_key:
                    self._show_exec_failure_message()
                    return
            else:
                api_key = settings.value(f"IA_Assistant/{selected_api}_ApiKey", "") or \
                          settings.value("IA_Assistant/localApiToken", "")
                api_url = settings.value(f"IA_Assistant/{selected_api}_ApiUrl", "") or \
                          settings.value("IA_Assistant/localApiUrl", "")
                if not api_url:
                    self._show_exec_failure_message()
                    return

            # Cria worker temporário apenas para a chamada síncrona
            temp_worker = ApiWorker(
                selected_api, api_key, correction_prompt, api_url,
                system_prompt=ApiWorker.SYSTEM_PROMPT
            )

            # Executa de forma síncrona na thread principal — é seguro porque
            # é uma única chamada rápida de correção, não uma requisição longa
            if "Gemini" in selected_api:
                corrected_text, _, _ = temp_worker._call_gemini()
            elif "Claude" in selected_api:
                corrected_text, _, _ = temp_worker._call_claude()
            else:
                corrected_text, _, _ = temp_worker._call_openai_compatible()

            # Extrai o código corrigido
            import re as _re
            matches = _re.findall(r"```python\s+(.*?)\s*```", corrected_text, _re.DOTALL)
            if not matches:
                self.conversation_view.append(
                    "<p style='color:orange;padding:6px;border-radius:4px;'>"
                    "⚠️ Auto-correção: a IA não retornou código corrigido.</p>"
                )
                self._show_exec_failure_message()
                return

            corrected_code = matches[0].strip()
            self.last_response_code = corrected_code

            # Mostra o código corrigido no chat
            self.conversation_view.append(
                "<p style='background:#e8f5e9;padding:6px;border-radius:4px;"
                "border-left:3px solid #4caf50;'>"
                "🔄 <b>Código corrigido automaticamente.</b> Executando...</p>"
            )
            QApplication.processEvents()

        except Exception as e:
            # Captura apenas erros da chamada à API — não da execução do código
            QgsMessageLog.logMessage(
                f"LLM-GeoAssistant – auto-correção (API) falhou: {e}", "LLM-GeoAssistant", Qgis.Warning
            )
            self._show_exec_failure_message()
            return

        # Executa fora do try/except da API — erros de execução não contaminam
        # a mensagem de "auto-correção não possível"
        self._exec_corrected_code(corrected_code)

    def _exec_corrected_code(self, code):
        """Executa o código corrigido sem disparar nova auto-correção.
        Reutiliza a lógica de exec() mas reporta o resultado sem loop."""
        import io  as _io
        import sys as _sys

        _qgis_core = _sys.modules.get('qgis.core')
        if _qgis_core is None:
            import qgis.core as _qgis_core  # noqa

        import builtins as _builtins
        exec_globals = {'__name__': '__main__', '__builtins__': _builtins, 'iface': self.iface}
        try:
            exec_globals.update({k: v for k, v in vars(_qgis_core).items() if not k.startswith('__')})
        except Exception:
            pass
        _qgis_gui = _sys.modules.get('qgis.gui')
        if _qgis_gui:
            try:
                exec_globals.update({k: v for k, v in vars(_qgis_gui).items()
                                     if not k.startswith('__') and k not in exec_globals})
            except Exception:
                pass
        _proc = _sys.modules.get('processing')
        if _proc:
            exec_globals['processing'] = _proc

        _stdout_buf = _io.StringIO()
        _stderr_buf = _io.StringIO()
        _orig_out   = _sys.stdout
        _orig_err   = _sys.stderr
        _orig_dout  = getattr(_sys, '__stdout__', None)
        _orig_derr  = getattr(_sys, '__stderr__', None)
        success     = True
        error_text  = ""

        try:
            _sys.stdout = _stdout_buf
            _sys.stderr = _stderr_buf
            exec(compile(code, "<ia_assistant_corrected>", "exec"), exec_globals)  # noqa
        except Exception as _err:
            success    = False
            error_text = f"{type(_err).__name__}: {_err}"
        finally:
            _sys.stdout = _orig_out
            _sys.stderr = _orig_err
            try:
                if _orig_dout is not None:
                    _sys.__stdout__ = _orig_dout
                if _orig_derr is not None:
                    _sys.__stderr__ = _orig_derr
            except Exception:
                pass

        output  = _stdout_buf.getvalue()
        err_out = _stderr_buf.getvalue()

        # Mesma detecção de erros impressos via print() do fluxo principal
        _ERROR_PATTERNS = (
            "erro", "error", "traceback", "exception",
            "falhou", "failed", "não foi possível", "nao foi possivel",
            "unexpected type", "overloaded call", "member of enum",
            "is not defined", "has no attribute", "cannot ", "invalid ",
        )
        if success and output:
            _out_lower = output.lower()
            if any(p in _out_lower for p in _ERROR_PATTERNS):
                success    = False
                error_text = output.strip()

        if success:
            body  = output or "Código executado com sucesso.\nVerifique o mapa ou a lista de camadas."
            if err_out:
                body += f"\n[stderr]\n{err_out}"
            self._show_code_result_dialog("✅ Resultado (código corrigido)", body, False)
            self.conversation_view.append(
                "<p style='background:#e8f5e9;padding:6px;border-radius:4px;"
                "border-left:3px solid #4caf50;'>✅ Código corrigido executado com sucesso.</p>"
            )
        else:
            body = f"O código corrigido também gerou um erro:\n\n{error_text}\n"
            if output and output.strip() != error_text:
                body += f"\nSaída antes do erro:\n{output}"
            self._show_code_result_dialog("❌ Erro (após auto-correção)", body, True)
            self.conversation_view.append(
                f"<p style='background:#ffebee;padding:6px;border-radius:4px;"
                f"border-left:3px solid #f44336;'>"
                f"❌ Mesmo após auto-correção, o código falhou.<br>"
                f"<small>Use '📋 Copiar Código' e cole no Console Python para depurar manualmente.</small></p>"
            )
            self._show_exec_failure_message()

        # ── Actualiza a métrica da auto-correcção ─────────────────────────────
        try:
            if self.metrics_tracker.records:
                self.metrics_tracker.records[-1]["autocorrect_ok"] = success
                self.metrics_tracker._save()
        except Exception:
            pass

    def _show_exec_failure_message(self, error_detail=""):
        """Exibe mensagem orientativa ao usuário quando o código falha mesmo após
        a tentativa de autocorreção. A mensagem é contextualizada com o nome
        do provedor e do modelo atualmente configurados."""
        try:
            settings     = QSettings()
            selected_api = self.api_selector.currentText()

            # Monta nome legível do modelo em uso
            if "Gemini" in selected_api:
                model     = settings.value("IA_Assistant/geminiModelName", "gemini-2.5-flash")
                model_str = f"Gemini ({model})"
            elif "Claude" in selected_api:
                model     = settings.value("IA_Assistant/Claude (Anthropic)_ModelName",
                                           "claude-sonnet-4-6")
                model_str = f"Claude ({model})"
            else:
                model     = (settings.value(f"IA_Assistant/{selected_api}_ModelName", "") or
                             settings.value("IA_Assistant/localModelName", ""))
                model_str = f"{selected_api} ({model})" if model else selected_api

            self.conversation_view.append(
                f"<p style='background:#fff3cd;padding:8px;border-radius:4px;"
                f"border-left:3px solid #ff9800;'>"
                f"⚠️ <b>O código não pôde ser executado automaticamente.</b><br><br>"
                f"Você pode:<br>"
                f"• Copiar o erro acima e pedir ao <b>{model_str}</b> para corrigir "
                f"(basta colar no campo de mensagem abaixo)<br>"
                f"• Usar o botão <b>📋 Copiar Código</b> e colar no "
                f"<b>Console Python do QGIS</b> (Plugins → Console Python) "
                f"para depurar e ajustar manualmente"
                f"</p>"
            )
        except Exception as e:
            QgsMessageLog.logMessage(
                f"LLM-GeoAssistant – erro em _show_exec_failure_message: {e}",
                "LLM-GeoAssistant", Qgis.Warning
            )

    def _exec_via_console_editor(self, code):
        """Abre o editor do Console Python com o código inserido.
        Mantido como utilitário para uso futuro; não integrado ao fluxo
        principal de execução."""
        """Camada 2: abre o editor do Console Python com o código inserido
        e tenta acionar o Run programaticamente via QTimer."""
        def _open_console():
            for method in (
                lambda: self.iface.openPythonConsole(),
                lambda: self.iface.actionShowPythonDialog().trigger(),
            ):
                try:
                    method()
                    return
                except Exception:
                    pass
            try:
                from console import console as _cm
                _cm.show_console()
            except Exception:
                pass

        _open_console()
        for _ in range(8):
            QApplication.processEvents()

        from console import console as _cm
        cons = getattr(_cm, '_console', None)
        if cons is None:
            raise RuntimeError("Console não disponível")

        # Localiza o editor de abas
        editor_widget = None
        for attr in ('tabEditorWidget', 'editor', 'tab_editor'):
            candidate = getattr(cons, attr, None)
            if candidate is None:
                inner = getattr(cons, 'console', None)
                if inner:
                    candidate = getattr(inner, attr, None)
            if candidate is not None:
                editor_widget = candidate
                break

        if editor_widget is None or not hasattr(editor_widget, 'newTabEditor'):
            raise RuntimeError("Editor de abas não encontrado")

        # Tenta abrir com content= (QGIS 3.x recente); fallback para versões sem esse parâmetro
        try:
            editor_widget.newTabEditor(filename=None, content=code)
        except TypeError:
            # Versões mais antigas não aceitam content= — abre aba vazia e insere via clipboard
            editor_widget.newTabEditor(filename=None)
            QApplication.clipboard().setText(code)
            self.conversation_view.append(
                "<p style='background:#fff3cd;padding:6px;border-radius:4px;'>"
                "▶ Código copiado para a área de transferência.<br>"
                "Cole com <b>Ctrl+V</b> no editor e pressione <b>F5</b> para executar.</p>"
            )
        QApplication.processEvents()

        # Tenta acionar o Run programaticamente após o editor carregar
        def _try_run():
            try:
                for run_attr in ('runScriptCode', 'run', '_runScript'):
                    runner = getattr(editor_widget, run_attr, None)
                    if runner and callable(runner):
                        runner()
                        return
                # Tenta via atalho F5 no widget ativo
                from qgis.PyQt.QtGui import QKeyEvent
                from qgis.PyQt.QtCore import QEvent as _QEvent
                f5 = QKeyEvent(_QEvent.Type.KeyPress, Qt.Key.Key_F5, Qt.KeyboardModifier.NoModifier)
                QApplication.sendEvent(editor_widget, f5)
            except Exception:
                pass

        QTimer.singleShot(600, _try_run)

        self.conversation_view.append(
            "<p style='background:#e8f5e9;padding:6px;border-radius:4px;"
            "border-left:3px solid #4caf50;'>"
            "▶ Código aberto no Editor do Console Python.<br>"
            "Clique em <b>▶ Run</b> ou pressione <b>F5</b> para executar.</p>"
        )

    def _exec_via_temp_file(self, code):
        """Camada 3: salva o código em arquivo temporário e abre no editor do console."""
        tmp = tempfile.NamedTemporaryFile(
            mode='w', suffix='_ia_assistant.py', delete=False, encoding='utf-8'
        )
        tmp.write(code)
        tmp.close()
        tmp_path = tmp.name

        try:
            from console import console as _cm
            cons = getattr(_cm, '_console', None)
            if cons:
                for attr in ('tabEditorWidget', 'editor', 'tab_editor'):
                    candidate = getattr(cons, attr, None)
                    if candidate and hasattr(candidate, 'newTabEditor'):
                        candidate.newTabEditor(filename=tmp_path)
                        QApplication.processEvents()
                        self.conversation_view.append(
                            f"<p style='background:#e8f5e9;padding:6px;border-radius:4px;'>"
                            f"▶ Código salvo em <code>{tmp_path}</code> e aberto no Editor.<br>"
                            f"Pressione <b>F5</b> para executar.</p>"
                        )
                        return
        except Exception:
            pass

        self.conversation_view.append(
            f"<p style='padding:6px;'>▶ Código salvo em:<br><code>{tmp_path}</code><br>"
            f"Abra o Console Python (Plugins → Console Python) e execute com F5.</p>"
        )

    def copy_code(self):
        if not self.last_response_code:
            return
        QApplication.clipboard().setText(self.last_response_code)
        original = self.copy_code_button.text()
        self.copy_code_button.setText(tr("copied_feedback"))
        QTimer.singleShot(1500, lambda: self.copy_code_button.setText(original))

    # ── Sugestões contextuais ─────────────────────────────────────────────────
    def update_suggestions(self):
        """Gera sugestões de ações contextualizadas com base nas camadas e seleções do projeto.
        As sugestões substituem os antigos botões fixos de ação rápida — são dinâmicas
        e refletem o estado real do projeto aberto."""
        try:
            suggestions  = []
            project      = QgsProject.instance()
            valid_ids    = set(project.mapLayers().keys())
            all_layers   = [l for lid, l in project.mapLayers().items() if lid in valid_ids]
            vector_layers = [l for l in all_layers if isinstance(l, QgsVectorLayer)]
            raster_layers = [l for l in all_layers if isinstance(l, QgsRasterLayer)]
            active_layer  = self.iface.activeLayer() if self.iface else None

            # ── Sem camadas carregadas ──────────────────────────────
            if not all_layers:
                suggestions += [
                    "Como carregar um shapefile no QGIS?",
                    "Como conectar ao PostGIS?",
                    "Como baixar dados do OpenStreetMap?",
                ]
                self.suggestions_combo.clear()
                for s in suggestions:
                    self.suggestions_combo.addItem(s)
                return

            # ── Sugestões de análise — camada ativa ────────────────
            if active_layer and active_layer.id() in valid_ids:
                if isinstance(active_layer, QgsVectorLayer):
                    geom = active_layer.geometryType()
                    sel  = active_layer.selectedFeatureCount()
                    cnt  = active_layer.featureCount()
                    fname = active_layer.name()

                    # Análise geral da camada ativa
                    suggestions.append(f"Analisar estatísticas da camada '{fname}'")

                    # Seleção ativa
                    if sel > 0:
                        suggestions += [
                            f"Analisar as {sel} feições selecionadas em '{fname}'",
                            f"Exportar feições selecionadas de '{fname}'",
                            f"Criar buffer das feições selecionadas",
                        ]

                    # Por tipo de geometria
                    if geom == QgsWkbTypes.PolygonGeometry:
                        suggestions += [
                            f"Verificar geometrias inválidas em '{fname}'",
                            f"Sugerir simbologia para a camada '{fname}'",
                            f"Calcular áreas e perímetros de '{fname}'",
                        ]
                    elif geom == QgsWkbTypes.LineGeometry:
                        suggestions += [
                            f"Calcular comprimento total das linhas em '{fname}'",
                            f"Sugerir estilo para camada de linhas '{fname}'",
                        ]
                    elif geom == QgsWkbTypes.PointGeometry:
                        suggestions += [
                            f"Criar mapa de calor dos pontos em '{fname}'",
                            f"Calcular densidade de pontos em '{fname}'",
                        ]

                    # Volume de dados
                    if cnt > 1000:
                        suggestions.append(f"Como otimizar a performance de '{fname}' ({cnt:,} feições)?")

                    # Campos específicos detectados
                    field_names = {f.name().lower() for f in active_layer.fields()}
                    if any(k in field_names for k in ("nome", "name", "label")):
                        suggestions.append(f"Configurar rótulos automáticos em '{fname}'")
                    if any(k in field_names for k in ("populacao", "population", "pop")):
                        suggestions.append(f"Criar mapa temático de população em '{fname}'")
                    if any(k in field_names for k in ("data", "date", "ano", "year")):
                        suggestions.append(f"Analisar distribuição temporal dos dados de '{fname}'")
                    if any(k in field_names for k in ("area", "área")):
                        suggestions.append(f"Verificar consistência dos valores de área em '{fname}'")

                elif isinstance(active_layer, QgsRasterLayer):
                    fname = active_layer.name()
                    suggestions += [
                        f"Analisar o raster '{fname}' (resolução, bandas, valores)",
                        f"Sugerir visualização para o raster '{fname}'",
                        f"Como reprojetar o raster '{fname}'?",
                    ]

            # ── Sugestões globais do projeto ────────────────────────
            if len(vector_layers) > 1:
                suggestions.append("Analisar relações espaciais entre as camadas do projeto")
                suggestions.append("Verificar se as camadas estão no mesmo CRS")

            no_crs = [l for l in vector_layers if not l.crs().isValid()]
            if no_crs:
                suggestions.append(f"Definir CRS para {len(no_crs)} camada(s) sem projeção")

            if raster_layers and vector_layers:
                suggestions.append("Como extrair valores do raster para os pontos vetoriais?")

            # ── Sugestões de workflow ────────────────────────────────
            suggestions += [
                "Sugerir um workflow para processar os dados do projeto atual",
                "Quais análises são possíveis com as camadas carregadas?",
            ]

            # Deduplica e limita a 12 itens
            self.suggestions_combo.clear()
            for s in list(dict.fromkeys(suggestions))[:12]:
                self.suggestions_combo.addItem(s)

        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em update_suggestions: {e}", "LLM-GeoAssistant", Qgis.Warning)

    # ── Ações ─────────────────────────────────────────────────────────────────
    def apply_template(self, template):
        """Aplica um template fixo ao campo de prompt.
        O prompt é enviado com uma instrução de contexto adaptativo: se o template
        não se aplicar ao projeto atual, a IA explica e oferece alternativas."""
        context_prefix = (
            "[TEMPLATE ACIONADO PELO USUÁRIO — RESPOSTA ADAPTATIVA]\n"
            "Se esta análise não se aplicar ao estado atual do projeto "
            "(ex: não há camada vetorial para simbologia, ou o projeto está vazio), "
            "NÃO retorne erro. Explique brevemente por que não se aplica e ofereça "
            "uma alternativa útil com o que está disponível.\n\n"
        )
        self.prompt_input.setPlainText(context_prefix + template['prompt'])
        self.on_send_button_clicked()

    def quick_action(self, prompt):
        """Envia uma ação rápida diretamente como prompt."""
        self.prompt_input.setPlainText(prompt)
        self.on_send_button_clicked()

    def use_suggestion(self):
        """Envia a sugestão contextual selecionada no combo como prompt."""
        s = self.suggestions_combo.currentText()
        if s:
            self.prompt_input.setPlainText(s)
            self.on_send_button_clicked()

    # ── Anexar arquivo ────────────────────────────────────────────────────────
    def attach_file(self):
        """Abre seletor de arquivo, informa o custo estimado em tokens,
        solicita confirmação do usuário e oferece opção de persistência
        do anexo por múltiplas mensagens."""
        try:
            file_path, _ = QFileDialog.getOpenFileName(
                self, tr("attach_dialog_title"), "", tr("attach_filter")
            )
            if not file_path:
                return
            file_name = os.path.basename(file_path)
            ext       = os.path.splitext(file_name)[1].lower()
            content   = ""
            total_lines = 0

            # ── Leitura completa do arquivo sem limite de linhas ──────────────
            if ext in ('.csv', '.tsv'):
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()
                total_lines = len(lines)
                content = f"[CSV: {file_name} | {total_lines} linhas]\n" + "".join(lines)

            elif ext in ('.xlsx', '.xls'):
                try:
                    import importlib
                    if ext == '.xlsx':
                        openpyxl = importlib.import_module('openpyxl')
                        wb   = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
                        rows = list(wb.active.iter_rows(values_only=True))
                        wb.close()
                    else:
                        xlrd = importlib.import_module('xlrd')
                        wb   = xlrd.open_workbook(file_path)
                        ws   = wb.sheet_by_index(0)
                        rows = [ws.row_values(i) for i in range(ws.nrows)]
                    total_lines = len(rows)
                    content = f"[Excel: {file_name} | {total_lines} linhas]\n"
                    content += "\n".join("\t".join(str(v) for v in r) for r in rows)
                except ImportError:
                    content = (f"[Excel: {file_name}]\n"
                               "⚠️ openpyxl não instalado. Instale: pip install openpyxl")
                    total_lines = 1
                except Exception as e:
                    content = f"[Erro ao ler Excel: {e}]"
                    total_lines = 1

            elif ext == '.json':
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    raw = f.read()
                total_lines = raw.count('\n') + 1
                content = f"[JSON: {file_name} | {total_lines} linhas]\n{raw}"

            else:
                with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                    lines = f.readlines()
                total_lines = len(lines)
                content = f"[Texto: {file_name} | {total_lines} linhas]\n" + "".join(lines)

            # ── Estimativa de tokens e diálogo de confirmação ─────────────────
            est_tokens = max(1, len(content) // 4)

            msg = QMessageBox(self)
            msg.setWindowTitle("Confirmar anexo")
            msg.setIcon(QMessageBox.Icon.Question)
            msg.setText(
                f"<b>📎 {file_name}</b><br><br>"
                f"<table style='font-size:9pt;'>"
                f"<tr><td>Linhas:</td><td><b>{total_lines:,}</b></td></tr>"
                f"<tr><td>Tokens estimados:</td><td><b>~{est_tokens:,}</b>"
                f"&nbsp;<small style='color:#888;'>(≈ {est_tokens/1000:.1f}K tokens por mensagem)</small>"
                f"</td></tr>"
                f"</table><br>"
                f"<small style='color:#666;'>Este custo será consumido em <b>cada mensagem</b> "
                f"enquanto o arquivo estiver ativo.</small>"
            )
            msg.setTextFormat(Qt.TextFormat.RichText)

            btn_single   = msg.addButton("Usar uma vez", QMessageBox.ButtonRole.AcceptRole)
            btn_persist  = msg.addButton("📌 Manter ativo", QMessageBox.ButtonRole.ActionRole)
            msg.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            msg.exec_()

            clicked = msg.clickedButton()
            if clicked is None or clicked.text() == "Cancelar":
                return

            persist = (clicked is btn_persist)

            file_entry = {
                'nome':     file_name,
                'caminho':  file_path,
                'conteudo': content,
                'tokens':   est_tokens,
                'linhas':   total_lines,
                'persist':  persist,
            }

            # ── Atualiza estado e interface ───────────────────────────────────
            if persist:
                self._persistent_attachment = file_entry
                self._update_persistent_attachment_indicator()
                self.conversation_view.append(
                    f"<p style='background:#e3f2fd;padding:8px;border-radius:4px;"
                    f"border-left:4px solid #1976d2;'>"
                    f"📌 <b>{file_name}</b> anexado e mantido ativo "
                    f"<small style='color:#555;'>({total_lines:,} linhas · ~{est_tokens:,} tokens/mensagem)</small>"
                    f"</p>"
                )
            else:
                self.attached_files.append(file_entry)
                self.conversation_view.append(
                    f"<p style='background:#e8f5e9;padding:8px;border-radius:4px;"
                    f"border-left:4px solid #4caf50;'>"
                    f"📎 <b>{file_name}</b> anexado para esta mensagem "
                    f"<small style='color:#555;'>({total_lines:,} linhas · ~{est_tokens:,} tokens)</small>"
                    f"</p>"
                )
                self._update_attach_btn_style()

        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Erro ao anexar arquivo: {e}")
            QgsMessageLog.logMessage(
                f"Erro em attach_file: {e}\n{traceback.format_exc()}", "LLM-GeoAssistant", Qgis.Warning
            )

    def _update_attach_btn_style(self):
        """Atualiza o estilo e tooltip do botão de anexo conforme o estado atual."""
        has_single   = bool(self.attached_files)
        has_persist  = self._persistent_attachment is not None
        if has_persist:
            pf = self._persistent_attachment
            self.attach_file_btn.setStyleSheet(
                "QPushButton{background:#1976d2;color:white;border-radius:3px;}"
                "QPushButton:hover{background:#1565c0;}"
            )
            tip = (f"📌 Ativo: {pf['nome']} ({pf['linhas']:,} linhas · ~{pf['tokens']:,} tokens/msg)\n"
                   f"Clique para substituir ou adicionar arquivo.")
            if has_single:
                names = ", ".join(f['nome'] for f in self.attached_files)
                tip += f"\n📎 Uso único: {names}"
            self.attach_file_btn.setToolTip(tip)
        elif has_single:
            names = ", ".join(f['nome'] for f in self.attached_files)
            self.attach_file_btn.setStyleSheet(
                "QPushButton{background:#388e3c;color:white;border-radius:3px;}"
                "QPushButton:hover{background:#2e7d32;}"
            )
            self.attach_file_btn.setToolTip(f"📎 {names} (uso único)")
        else:
            self.attach_file_btn.setStyleSheet("")
            self.attach_file_btn.setToolTip(
                "Anexar arquivo ao contexto da conversa.\n"
                "Formatos: CSV, XLSX, TXT, JSON.\n"
                "O custo estimado em tokens é informado antes da confirmação.\n"
                "O arquivo pode ser mantido ativo por múltiplas mensagens."
            )

    def _update_persistent_attachment_indicator(self):
        """Atualiza o botão de anexo para refletir o arquivo persistente ativo."""
        self._update_attach_btn_style()

    def _clear_persistent_attachment(self):
        """Remove o arquivo persistente ativo e restaura o botão ao estado padrão."""
        self._persistent_attachment = None
        self._update_attach_btn_style()

    # ── Exportar ──────────────────────────────────────────────────────────────
    def export_conversation(self, format_type):
        try:
            if not self.conversation_manager.history:
                QMessageBox.warning(self, "Aviso", "Nenhuma conversa para exportar!")
                return
            history = []
            for h in self.conversation_manager.history:
                ts = datetime.fromtimestamp(h['timestamp']).strftime("%d/%m/%Y %H:%M")
                history.append({'role': 'user',      'content': h['user'], 'timestamp': ts})
                history.append({'role': 'assistant', 'content': h['ai'],  'timestamp': ts})

            if format_type == 'HTML_MAP':
                file_path, _ = QFileDialog.getSaveFileName(
                    self, "Exportar Relatório HTML + Mapa",
                    "relatorio_ia_qgis_mapa.html",
                    "Arquivos HTML (*.html)"
                )
                if file_path:
                    canvas = self.iface.mapCanvas()
                    self.exporter._to_html_with_map(history, file_path, canvas)
                    QMessageBox.information(self, "Sucesso",
                        f"Relatório com mapa exportado!\n{file_path}")
            else:
                ext_map = {'HTML': '*.html', 'TXT': '*.txt', 'MD': '*.md'}
                file_path, _ = QFileDialog.getSaveFileName(
                    self, f"Exportar como {format_type}",
                    f"relatorio_ia_qgis.{format_type.lower()}",
                    f"Arquivos {format_type} ({ext_map[format_type]})"
                )
                if file_path:
                    self.exporter.export_conversation(history, format_type, file_path)
                    QMessageBox.information(self, "Sucesso", f"Exportado!\n{file_path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Erro ao exportar: {e}")
            QgsMessageLog.logMessage(f"Erro em export_conversation: {e}", "LLM-GeoAssistant", Qgis.Warning)

    def export_metrics(self):
        """Abre janela com resumo das métricas de execução e opção de salvar JSON."""
        try:
            dlg = QDialog(self)
            dlg.setWindowTitle("📊 Métricas de Execução de Código")
            dlg.setMinimumSize(560, 440)
            dlg.setStyleSheet("font-family: Arial; font-size: 10pt;")
            lay = QVBoxLayout(dlg)
            lay.setSpacing(8)
            lay.setContentsMargins(16, 16, 16, 12)

            # Título
            title = QLabel("📊 Métricas de Qualidade das Execuções de Código")
            title.setStyleSheet(
                "font-size: 12pt; font-weight: bold; color: #1976d2; "
                "padding-bottom: 6px; border-bottom: 1px solid #e0e0e0;"
            )
            lay.addWidget(title)

            # Área de texto com as estatísticas
            tb = QPlainTextEdit()
            tb.setReadOnly(True)
            summary = self.metrics_tracker.summary_text()
            tb.setPlainText(summary)
            tb.setStyleSheet(
                "font-family: Consolas, 'Courier New', monospace; font-size: 9pt; "
                "background: #f8f9fa; border: 1px solid #dee2e6; border-radius: 4px; "
                "padding: 8px;"
            )
            lay.addWidget(tb)

            # Nota informativa
            note = QLabel(
                "💡 O arquivo JSON completo fica salvo automaticamente em:\n"
                f"   {self.metrics_tracker._metrics_file}"
            )
            note.setStyleSheet("color: #666; font-size: 8.5pt; padding: 4px 0;")
            note.setWordWrap(True)
            lay.addWidget(note)

            # Botões
            hb = QHBoxLayout()

            btn_save = QPushButton("💾 Salvar JSON")
            btn_save.setStyleSheet(
                "QPushButton{background:#1976d2;color:white;border-radius:4px;"
                "padding:6px 14px;font-weight:bold;}"
                "QPushButton:hover{background:#1565c0;}"
            )
            def _save():
                path, _ = QFileDialog.getSaveFileName(
                    dlg, "Salvar Métricas",
                    "ia_assistant_metricas.json",
                    "JSON (*.json)"
                )
                if path:
                    import shutil as _sh
                    try:
                        _sh.copy2(self.metrics_tracker._metrics_file, path)
                        QMessageBox.information(dlg, "Salvo",
                            f"Métricas salvas em:\n{path}")
                    except Exception as e_save:
                        QMessageBox.warning(dlg, "Erro", str(e_save))
            btn_save.clicked.connect(_save)

            btn_clear = QPushButton("🗑 Limpar métricas")
            btn_clear.setStyleSheet(
                "QPushButton{background:#f5f5f5;color:#555;border:1px solid #ccc;"
                "border-radius:4px;padding:6px 14px;}"
                "QPushButton:hover{background:#ffebee;color:#c62828;border-color:#ef9a9a;}"
            )
            def _clear():
                if QMessageBox.question(
                    dlg, "Limpar métricas",
                    "Apagar todas as métricas registradas?\nEssa ação não pode ser desfeita.",
                    _MB_YES | _MB_NO
                ) == _MB_YES:
                    self.metrics_tracker.clear()
                    tb.setPlainText("Métricas apagadas.")
            btn_clear.clicked.connect(_clear)

            btn_close = QPushButton("Fechar")
            btn_close.setStyleSheet(
                "QPushButton{background:#f5f5f5;border:1px solid #ccc;"
                "border-radius:4px;padding:6px 14px;}"
                "QPushButton:hover{background:#e0e0e0;}"
            )
            btn_close.clicked.connect(dlg.accept)

            hb.addWidget(btn_save)
            hb.addWidget(btn_clear)
            hb.addStretch()
            hb.addWidget(btn_close)
            lay.addLayout(hb)

            dlg.exec()

        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Erro ao exibir métricas: {e}")
            QgsMessageLog.logMessage(f"Erro em export_metrics: {e}", "LLM-GeoAssistant", Qgis.Warning)

    # ── Limpar ────────────────────────────────────────────────────────────────
    def clear_conversation(self):
        """Limpa o histórico completo — memória e arquivo JSON persistido.
        Esta é uma das três situações em que o histórico é zerado:
        1. Botão Limpar (aqui)
        2. Troca de provedor/modelo (_on_api_changed)
        3. Fechar o painel do plugin (closeEvent — NÃO apaga, apenas esconde)
        """
        try:
            if QMessageBox.question(
                self, tr("clear_title"), tr("clear_confirm"),
                _MB_YES | _MB_NO
            ) == _MB_YES:
                self.conversation_manager.clear()   # apaga memória + arquivo JSON
                self.conversation_view.clear()
                self.prompt_input.clear()
                self.execute_code_button.setEnabled(False)
                self.copy_code_button.setEnabled(False)
                self.last_response_code = ""
                self.attached_files     = []
                self.current_html_size  = 0
                self.message_count      = 0
                self.smart_cache.clear()
                # Nota: as métricas de execução NÃO são apagadas aqui —
                # são acumuladas para análise comparativa entre sessões e provedores.
                # O arquivo execution_metrics.json é mantido no perfil do QGIS
                # em ia_assistant/ e pode ser acessado pelo menu Exportar → Métricas.
                self._show_welcome_message()
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro em clear_conversation: {e}", "LLM-GeoAssistant", Qgis.Warning)

    # ── Ajuda ─────────────────────────────────────────────────────────────────
    def show_help(self):
        help_text = """<div style='padding:10px;'>
<h2>🤖 LLM-GeoAssistant para QGIS</h2>

<h3>Como usar</h3>
<p>Digite sua pergunta na caixa de texto e clique em <b>Enviar</b> ou pressione <b>Ctrl+Enter</b>.
Use os botões de ação rápida ou templates para perguntas frequentes.</p>

<h3>📎 Anexar Arquivos</h3>
<p>Clique no botão <b>Anexos</b> para anexar CSV, XLSX, TXT ou JSON.
O custo estimado em tokens é informado antes da confirmação. Escolha <b>Usar uma vez</b>
para incluir o arquivo apenas na próxima mensagem, ou <b>📌 Manter ativo</b> para
persistir o conteúdo em todas as mensagens da sessão (indicado pelo botão azul).
O anexo persistente pode ser substituído a qualquer momento clicando novamente no botão.</p>

<h3>💻 Executar Código Python</h3>
<p>Quando a IA gerar código Python, os botões <b>▶ Executar</b> e <b>📋 Copiar</b> serão ativados.<br>
<b>Executar</b> envia o código diretamente ao Console Python do QGIS (3 camadas de fallback).<br>
<b>Copiar</b> copia o código para a área de transferência.</p>

<h3>📊 Tokens e Quota</h3>
<p>O indicador no topo mostra requisições e tokens do dia.
Clique nele para ver detalhes. A barra colorida indica uso da quota (verde → laranja → vermelho).<br>
Gemini gratuito: <b>15 req/min · 1.500 req/dia</b>.</p>

<h3>Controle de Dados Enviados</h3>
<p><b>Metadados:</b> campos e tipos de geometria das camadas.<br>
<b>Amostras:</b> valores reais das features (configurável, máx. 1000).<br>
<b>Análise espacial:</b> relações entre camadas e extensões.<br>
<b>Feições selecionadas:</b> informações sobre elementos selecionados.</p>

<h3>⚙️ APIs Suportadas</h3>
<p><b>Gemini (Google):</b> aistudio.google.com — tier gratuito disponível.<br>
<b>Local:</b> qualquer API compatível com OpenAI (Ollama, LM Studio, etc.).</p>

<h3>Atalhos</h3>
<p><b>Ctrl+Enter</b> — Enviar &nbsp;|&nbsp;
<b>Ctrl+L</b> — Limpar &nbsp;|&nbsp;
<b>Ctrl+S</b> — Exportar HTML &nbsp;|&nbsp;
<b>F1</b> — Esta ajuda</p>
</div>"""

        dlg = QDialog(self)
        dlg.setWindowTitle("Ajuda — LLM-GeoAssistant")
        dlg.setMinimumSize(520, 480)
        lay = QVBoxLayout(dlg)
        browser = QTextBrowser()
        browser.setHtml(help_text)
        browser.setReadOnly(True)
        lay.addWidget(browser)
        close_btn = QPushButton("Fechar")
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn)
        dlg.exec_()


# =========================================================
# CLASSE PRINCIPAL DO PLUGIN
# =========================================================
class IAAssistantPlugin:
    def __init__(self, iface):
        self.iface       = iface
        self.dock_widget = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.png')
        self.action = QAction(QIcon(icon_path), tr("toolbar_name"), self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.action.setCheckable(True)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(tr("menu_name"), self.action)

    def unload(self):
        try:
            self.iface.removePluginMenu(tr("menu_name"), self.action)
            self.iface.removeToolBarIcon(self.action)
        except Exception:
            pass
        if self.dock_widget:
            try:
                self._save_full_state()
                self.dock_widget.close()
                self.dock_widget = None
            except Exception:
                pass

    def run(self):
        try:
            if self.dock_widget:
                if self.dock_widget.isVisible():
                    self.dock_widget.hide()
                    self.action.setChecked(False)
                else:
                    self.dock_widget.show()
                    self.dock_widget.raise_()
                    self.dock_widget.setFocus()
                    self.action.setChecked(True)
                return

            self.dock_widget = IAAssistantDockWidget(self.iface.mainWindow(), self.iface)
            self.dock_widget.visibilityChanged.connect(self.action.setChecked)

            settings = QSettings()
            try:
                area_val  = settings.value("IA_Assistant/dockArea")
                dock_area = Qt.DockWidgetArea(int(area_val)) if area_val else \
                            Qt.DockWidgetArea.RightDockWidgetArea
            except (ValueError, TypeError):
                dock_area = Qt.DockWidgetArea.RightDockWidgetArea

            self.iface.addDockWidget(dock_area, self.dock_widget)

            saved_state = settings.value("IA_Assistant/mainWindowState")
            if saved_state:
                try:
                    self.iface.mainWindow().restoreState(saved_state)
                except Exception:
                    pass

            saved_geom = settings.value("IA_Assistant/dockGeometry")
            if saved_geom:
                try:
                    self.dock_widget.restoreGeometry(saved_geom)
                except Exception:
                    pass

            self.dock_widget.dockLocationChanged.connect(self._save_dock_state)
            self.dock_widget.topLevelChanged.connect(lambda _: self._save_full_state())

            # Persiste quando a janela principal é redimensionada — garante que
            # a largura do dock encaixado seja salva mesmo sem mover o splitter
            try:
                self.iface.mainWindow().resizeDocks(
                    [self.dock_widget],
                    [self.dock_widget.width()],
                    Qt.Orientation.Horizontal
                )
            except Exception:
                pass
            try:
                self.iface.mainWindow().installEventFilter(self._DockResizeFilter(self))
            except Exception:
                pass

            self.dock_widget.show()
            self.action.setChecked(True)

        except Exception as e:
            QgsMessageLog.logMessage(
                f"Erro ao abrir plugin: {e}\n{traceback.format_exc()}",
                "LLM-GeoAssistant", Qgis.Critical
            )
            QMessageBox.critical(None, "Erro", f"Erro ao abrir plugin: {e}")

    def _save_dock_state(self, area):
        try:
            settings = QSettings()
            if self.dock_widget:
                settings.setValue("IA_Assistant/dockGeometry", self.dock_widget.saveGeometry())
            try:
                area_value = int(area.value) if hasattr(area, 'value') else int(area)
            except (ValueError, TypeError, AttributeError):
                area_value = 2
            settings.setValue("IA_Assistant/dockArea", area_value)
            self._save_full_state()
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro ao salvar dock state: {e}", "LLM-GeoAssistant", Qgis.Warning)

    def _save_full_state(self):
        try:
            settings = QSettings()
            settings.setValue("IA_Assistant/mainWindowState", self.iface.mainWindow().saveState())
            if self.dock_widget:
                settings.setValue("IA_Assistant/dockGeometry", self.dock_widget.saveGeometry())
        except Exception as e:
            QgsMessageLog.logMessage(f"Erro ao salvar estado: {e}", "LLM-GeoAssistant", Qgis.Warning)

    class _DockResizeFilter(QObject):
        """Filtro de eventos na janela principal — salva o estado do dock
        sempre que a janela é redimensionada, garantindo que a largura do
        painel encaixado seja persistida corretamente."""
        def __init__(self, plugin):
            super().__init__()
            self._plugin = plugin

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Resize:
                try:
                    self._plugin._save_full_state()
                except Exception:
                    pass
            return False  # nunca consome o evento
