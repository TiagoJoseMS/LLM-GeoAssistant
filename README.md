# 🤖 LLM-GeoAssistant

Plugin para QGIS que integra modelos de linguagem de grande escala (LLMs) ao ambiente SIG para análise geoespacial assistida por inteligência artificial.

---

## ✨ Funcionalidades Principais

### 🎯 Assistente Contextualizado
- **Conversação natural**: faça perguntas sobre o seu projeto em linguagem natural
- **Contexto real do projeto**: a IA conhece as camadas carregadas, metadados,
  dados de amostra, feições selecionadas e o histórico da conversa
- **Histórico persistente**: a conversa é mantida entre sessões — fecha o QGIS
  e abre novamente sem perder o contexto
- **Análise adaptativa**: templates e sugestões adaptam-se ao estado atual do projeto

### 💻 Execução de Código Python
- **Execução direta com resultado em janela**: o código gerado pela IA é executado
  no ambiente real do QGIS sem abrir o Console Python; o resultado aparece numa
  janela dedicada e acumulativa
- **Janela de resultados persistente**: execute o código várias vezes (trocando
  a seleção, por exemplo) e veja todos os resultados acumulados lado a lado
- **Copiar para o Console**: usuários avançados podem copiar o código e usá-lo
  diretamente no Console Python para controle total

### 🔌 8 Provedores de IA Suportados
| Provedor | Tipo | Notas |
|---|---|---|
| Google Gemini | Nativo | Tier gratuito: 1.500 req/dia |
| Anthropic Claude | API própria | Haiku, Sonnet, Opus |
| OpenAI | OpenAI-compatível | GPT-4o, GPT-4o-mini |
| DeepSeek | OpenAI-compatível | deepseek-chat, deepseek-coder |
| Groq | OpenAI-compatível | Llama, Mixtral (tier gratuito) |
| Mistral | OpenAI-compatível | mistral-small, mistral-large |
| Together AI | OpenAI-compatível | Modelos open-source |
| Outra / Local | OpenAI-compatível | Ollama, LM Studio, qualquer endpoint |

### 🔒 Controle de Privacidade
- 4 checkboxes controlam exatamente o que é enviado à IA
- Limite de amostras configurável (0–1.000 feições por camada)
- Suporte a APIs locais para privacidade total

---

## 📥 Instalação

### Via Gerenciador de Plugins do QGIS (Recomendado)
1. Baixe o arquivo ZIP do plugin
2. No QGIS: **Plugins → Gerenciar e Instalar Plugins → Instalar de ZIP**
3. Selecione o arquivo e clique em **Instalar Plugin**

### Instalação Manual
Copie a pasta `ia_assistant_plugin` para:
- **Windows**: `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`
- **Linux**: `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/`
- **macOS**: `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/`

---

## ⚙️ Dependências Python

```bash
# Obrigatório apenas para o provedor Gemini
pip install google-generativeai --break-system-packages

# Opcional — melhora a formatação das respostas
pip install markdown --break-system-packages
```

> No Windows use o OSGeo4W Shell como administrador.

---

## 🔑 Configuração de APIs

### Google Gemini (Tier gratuito)
1. Acesse https://aistudio.google.com/ e crie uma API Key (formato: AIza...)
2. No plugin: **Configurar API → Gemini (Google)** → cole a chave

### Anthropic Claude
1. Acesse https://console.anthropic.com/ e crie uma API Key (formato: sk-ant-...)
2. No plugin: **Configurar API → Claude (Anthropic)** → cole a chave

### OpenAI / DeepSeek / Groq / Mistral / Together AI
1. Obtenha sua chave no painel do provedor
2. No plugin: **Configurar API** → selecione o provedor
3. A URL é pré-preenchida automaticamente — insira apenas a chave e o modelo

### API Local (Ollama / LM Studio)
1. Inicie seu servidor local
2. No plugin: **Configurar API → Outra / Local**
3. Insira a URL (ex: http://localhost:11434/v1/chat/completions) e o modelo

---

## 📖 Atalhos de Teclado

| Atalho | Ação |
|---|---|
| Ctrl+Enter | Enviar mensagem |
| Ctrl+L | Limpar conversa |
| Ctrl+S | Exportar conversa como HTML |
| F1 | Ajuda |

---

## 📋 Requisitos

- QGIS 3.16 ou superior
- Python 3.8 ou superior (incluído no QGIS)
- Conexão à internet (apenas para APIs em nuvem)
- google-generativeai (apenas para o provedor Gemini)
