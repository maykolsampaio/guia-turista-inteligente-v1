# 🇧🇷 Guia do Turista Inteligente (Flask + HTTPX + Google Auth + Gemini AI)

Aplicação web desenvolvida com o microframework **Flask** e Python moderno para orquestração de APIs externas com autenticação via **Google Identity Services (OAuth JWT)**, gerando roteiros de viagem com dados meteorológicos, cálculo de percurso rodoviário e guia turístico & culinário com inteligência artificial.

---

## 🚀 Como Executar o Projeto Localmente

### 1. Clonar o Repositório

```bash
git clone https://github.com/InstrutorExemplo/guia-turista-inteligente-v1.git
cd guia-turista-inteligente-v1
```

---

## 2. Criar e Ativar o Ambiente Virtual (`.venv`)

=== "Linux / macOS"
    ```bash
    python3 -m venv .venv
    source .venv/bin/activate
    ```

=== "Windows (PowerShell)"
    ```powershell
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    ```

---

### 3. Instalar as Dependências

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

---

### 4. Configurar as Chaves e Variáveis de Ambiente

Configure as variáveis no seu terminal. Gere uma chave de sessão local com
`python -c "import secrets; print(secrets.token_hex(32))"` e use o resultado em
`SECRET_KEY`. Não reutilize chaves entre ambientes.

```bash
export SECRET_KEY="CHAVE_ALEATORIA_GERADA_LOCALMENTE"
export GEMINI_API_KEY="SUA_CHAVE_GEMINI_AQUI"
export GOOGLE_CLIENT_ID="SEU_CLIENT_ID.apps.googleusercontent.com"
export PORT="8001"
```

> **Obtenção das chaves:** Gere `SECRET_KEY` localmente. Para IA, acesse o [Google AI Studio](https://aistudio.google.com/). Configure o `GOOGLE_CLIENT_ID` de um cliente OAuth autorizado; sem ele, o login Google fica desabilitado e o modo visitante continua disponível.

---

### 5. Iniciar o Servidor Flask

```bash
python app.py
```

Acesse a aplicação no navegador em:
👉 **`http://localhost:8001`**

---

## 📂 Estrutura do Projeto

```text
├── app.py                 # Aplicação Flask (Autenticação Google no Python com Sessão, SSR e Rotas)
├── config.py              # Constantes, UFs do Brasil, Client ID do Google e variáveis de ambiente
├── services.py            # Integrações com APIs externas via HTTPX (Open-Meteo, OSRM e validação de token Google OAuth)
├── planejamento.py        # Módulo de IA Gemini para geração de guia turístico e gastronomia
├── templates/
│   └── index.html         # Frontend Server-Side Rendering (Jinja2, Google Login URI, Cards e Accordion)
├── static/
│   ├── css/style.css      # Estilização responsiva em CSS
│   ├── js/app.js          # Comportamento de interface (Accordion)
│   └── data/
│       ├── estados_brasil.json # Mapeamento oficial das 27 UFs do Brasil
│       └── viagens.json        # Gerado em execução; não versionar dados pessoais
├── requirements.txt       # Lista de dependências Python
└── README.md              # Documentação e instruções de execução
```

---

## 🧪 Qualidade de Código e Linter

Para validar o código com as ferramentas da disciplina:

```bash
# Formatação e checagem de boas práticas (PEP 8)
ruff check . --fix

# Checagem estática de tipos (Type Hints)
mypy app.py services.py planejamento.py config.py
```

O arquivo `.env.example` documenta as variáveis, mas não é carregado
automaticamente. Defina-as no ambiente antes de iniciar. O modo debug fica
desativado por padrão; use `FLASK_DEBUG=1` apenas durante desenvolvimento local.
