# Navegador Stealth (Windows)

Aplicativo desktop para Windows baseado no **Camoufox** para abrir navegadores isolados e anti-rastreamento com 1 clique.

## Recursos
- **Sessão Limpa (Descartável):** Novo fingerprint a cada janela; sem salvar cookies, cache ou histórico.
- **Perfis Isolados:** Crie, limpe ou exclua perfis persistentes separados.
- **Proteções Anti-Rastreamento:** Bloqueio de WebRTC, ruído de Canvas/WebGL, cursor humanizado, bypass de COOP, GeoIP e sorteio/escolha de SO (`Windows`, `macOS`, `Linux`).
- **Suporte a Proxy:** `host:porta`, `host:porta:usuario:senha` e `http/https/socks4/socks5://usuario:senha@host:porta`.
- **Atualização Rápida do Camoufox:** Checagem rápida (<1s) no GitHub Releases com download em streaming mostrando porcentagem, MB e velocidade (MB/s).
- **Instalador Windows:** Baixa o release oficial do GitHub, instala em `%LOCALAPPDATA%\Programs\NavegadorStealth`, salva perfis em `%LOCALAPPDATA%\NavegadorStealth`, cria atalhos e registra desinstalador no Windows.

## Instalação (Windows)
1. Baixe `NavegadorStealth_Setup.exe` na aba [Releases](../../releases/latest).
2. Execute o instalador e clique em **Instalar**.
3. O app será instalado em `%LOCALAPPDATA%\Programs\NavegadorStealth` e ficará disponível no Menu Iniciar e na Área de Trabalho.

## Desenvolvimento e Build
```powershell
pip install -r requirements.txt
python src/build_exe.py
```
Os artefatos finais são gerados em `release/NavegadorStealth_Setup.exe` e `release/NavegadorStealth-win64.zip`.
