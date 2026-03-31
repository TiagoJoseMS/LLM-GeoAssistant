# Changelog — LLM-GeoAssistant para QGIS

Todas as mudanças notáveis neste projeto serão documentadas neste arquivo.
Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.0.0/).

---

## [1.2.16] — 2026-03-22

### ✨ Adicionado — Métricas de qualidade e modelos atualizados

- **Sistema de métricas de execução de código (ExecutionMetricsTracker)** — registra automaticamente para cada execução: provedor, modelo, resultado da 1ª tentativa, padrão de erro detectado, resultado da auto-correção e tempo de execução em ms. Dados persistidos em `execution_metrics.json` no perfil do QGIS. Útil para pesquisadores e usuários avançados que queiram avaliar a qualidade das respostas por provedor.

- **Exportação de métricas pelo menu Exportar** — nova opção "📊 Métricas de Execução (JSON)" no menu Exportar. Abre janela com resumo estatístico por provedor (taxa de sucesso, auto-correções, tempo médio, padrões de erro) e botão "Salvar JSON" para exportar os dados completos. Inclui opção de limpar as métricas acumuladas.

- **ComboBox editável de modelos em todos os provedores** — o campo "Nome do modelo" nos diálogos de configuração foi substituído por um ComboBox editável: lista os principais modelos de cada provedor para seleção rápida, mas permite digitar qualquer outro modelo diretamente. O usuário nunca fica preso a uma lista desatualizada.

### 🔧 Atualizado — Modelos padrão (março/2026)

| Provedor | Modelo anterior | Modelo atual |
|---|---|---|
| Gemini (Google) | `gemini-1.5-flash` | `gemini-2.5-flash` |
| Groq | `llama3-70b-8192` ⚠️ depreciado | `llama-3.3-70b-versatile` |
| OpenAI | `gpt-4o-mini` | `gpt-4.1-mini` |
| Mistral | `mistral-small` | `mistral-small-latest` |
| Claude | `claude-sonnet-4-5` | `claude-sonnet-4-6` |
| Together AI | `Llama-3-70b-chat-hf` | `Llama-3.3-70B-Instruct-Turbo` |

- **Aviso no Groq**: o diálogo de configuração exibe alerta explicando que `llama3-70b-8192` foi depreciado em maio/2025 e orientando para `llama-3.3-70b-versatile`.
- **Fallback inteligente**: se o campo de modelo estiver vazio ao salvar, o primeiro da lista do provedor é usado automaticamente — sem travar nem dar erro.

### 🗑️ Removido
- `set_scenario_label()` — método de laboratório removido; não era adequado para uso em produção.
- Botão `📊` da toolbar — métricas acessíveis exclusivamente pelo menu Exportar, mantendo a toolbar limpa.

---

## [1.2.15] — 2026-03-20

### 🐛 Corrigido — Detecção de erros em output capturado
- **Falsos positivos de sucesso quando o código imprimia erros via print()** — código gerado pela IA frequentemente envolve operações em try/except e imprime o erro via `print()` em vez de propagar a exceção. O `exec()` terminava sem lançar exceção e o plugin reportava "executado com sucesso". Corrigido com análise do output capturado contra lista de padrões textuais: `"unexpected type"`, `"member of enum"`, `"has no attribute"`, `"cannot "`, `"invalid "`, além dos padrões PT+EN já existentes.

---

## [1.2.8] — 2026-03-15

### 🔧 Melhorado — Layout e persistência
- **Largura mínima do painel reduzida** de 400px para 320px — encaixa com mais discrição na área de trabalho do QGIS, especialmente em telas menores.
- **Persistência automática do tamanho do painel** — `resizeEvent` salva a geometria a cada redimensionamento; na próxima abertura o painel abre no último tamanho definido.

### 🐛 Corrigido — Execução de código
- **Botão Run do Console Python desabilitado após exec()** — restauração de `sys.__stdout__` e `sys.__stderr__` além de `sys.stdout`/`sys.stderr`.
- **Console Python não abre mais automaticamente** — `execute_code()` usa apenas exec() direto; camadas 2 e 3 mantidas como métodos privados para uso futuro opcional.

### ✨ Adicionado
- **Mensagem orientativa contextualizada** ao falhar mesmo após auto-correção — `_show_exec_failure_message()` lê o provedor e modelo em uso e exibe orientações específicas.

---

## [1.2.2] — 2026-03-15

### 🔧 Melhorado
- **Mensagem de espera na janela de resultados durante auto-correção** — ao detectar erro de runtime, a janela exibe imediatamente "⏳ Corrigindo automaticamente..." antes da chamada à API.

---

## [1.2.1] — 2026-03-15

### 🔧 Melhorado — Qualidade do código gerado pela IA
- **Bloco de compatibilidade expandido com exemplos completos** — além do que não fazer, inclui exemplo funcional completo de rotulagem, imports corretos via `qgis.PyQt`, e padrões por versão do QGIS.
- **Namespace disponível no contexto** — lista real de classes disponíveis sem import, gerada dinamicamente de `sys.modules`.

---

## [1.2.0] — 2026-03-15

### ✨ Adicionado — Resiliência de código gerado pela IA
- **Detecção de versão do QGIS em tempo de execução** — `_get_qgis_version_info()` inclui a versão no bloco de configuração enviado à IA.
- **Dicionário de compatibilidade de API por versão** — `_get_compat_block(major, minor)` retorna padrões corretos e incorretos para a versão detectada. Extensível: nova versão = nova entrada no dicionário.
- **Auto-correção automática de código** — quando `exec()` captura um erro, o plugin envia código + traceback à IA pedindo correção. Apenas 1 tentativa, sem risco de loop.
- **`_exec_corrected_code()`** — executa o código corrigido sem disparar nova auto-correção.

---

## [1.1.8] — 2026-03-15

### 🔧 Compatibilidade Qt5 / Qt6
- Helpers `_MB_YES`/`_MB_NO` e `_cursor_end()` resolvem enumerações renomeadas entre Qt5 e Qt6.
- Acesso a ícones do sistema via `getattr` em cadeia com fallback automático.

---

## [1.0.8] — 2026-03-15

### ✨ Adicionado
- **Claude (Anthropic)** adicionado como provedor.
- **Histórico inteligente com persistência entre sessões** — janela deslizante de 8 interações completas + resumo comprimido. Persiste em JSON no perfil do QGIS.
- **Regras de reset do histórico**: (1) botão Limpar, (2) troca de provedor/modelo. Fechar o painel NÃO apaga o histórico.

---

## [1.0.7] — 2026-03-15

### ✨ Adicionado
- **8 provedores de IA**: Gemini, Claude, OpenAI, DeepSeek, Groq, Mistral, Together AI e Outra/Local.
- **Configuração automática de URL por provedor**.
- **Sugestões contextuais dinâmicas** — combo substituindo os 6 botões fixos anteriores.

---

## [1.0.0] — 2025-01-31

### ✨ Versão inicial
- Suporte a múltiplos provedores de IA.
- Templates de análise pré-configurados.
- Exportação de conversas (HTML, TXT, MD).
- Execução segura de código PyQGIS gerado pela IA.
- Controles granulares de privacidade.
- Cache inteligente LRU.
- Compatibilidade com Qt5 e Qt6.
- Atalhos de teclado (Ctrl+Enter, Ctrl+L, Ctrl+S, F1).
