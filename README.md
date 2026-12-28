# Plex Curator

Aplicativo desktop/web local para **Windows e macOS** (Apple Silicon & Intel) que descobre filmes e séries bem avaliados, acompanha o que você está assistindo no **Plex**, baixa automaticamente na melhor qualidade **4K HDR compatível com TV Samsung** (via motor embutido `libtorrent` — sem precisar instalar Python ou qBittorrent) e organiza tudo nas pastas locais da sua biblioteca do Plex.

---

## ⬇ Download e Instalação (Windows)

Não precisa instalar Python, qBittorrent nem configurar nada avançado:

1. Acesse a página de [**Releases**](https://github.com/lfduduch/plex-curator/releases/latest) e baixe **`PlexCurator-Setup-v1.2.2.exe`**.
2. Execute o instalador (não exige permissão de Administrador — instala em `%LOCALAPPDATA%\Programs\PlexCurator`).
3. Na primeira abertura, clique em **Entrar com Plex (1 clique)** para conectar sua conta e bibliotecas automaticamente.
4. O aplicativo fica disponível discretamente no **ícone da bandeja do Windows** (ao lado do relógio) e verifica atualizações automaticamente.

---

## 🍎 Download e Instalação (macOS — Apple Silicon & Intel)

Compatível com **macOS 12 Monterey ou superior** (Apple Silicon `arm64` M1–M4 e Intel `x86_64`):

1. Acesse a página de [**Releases**](https://github.com/lfduduch/plex-curator/releases/latest) e baixe o `.dmg` da sua arquitetura:
   - **Apple Silicon (M1 / M2 / M3 / M4):** `PlexCurator-v1.2.2-macos-arm64.dmg`
   - **Mac Intel:** `PlexCurator-v1.2.2-macos-x86_64.dmg`
2. Abra o `.dmg` e arraste **Plex Curator** para a pasta **Aplicativos** (`Applications`).
3. Na primeira abertura (build sem assinatura paga da Apple Developer ID), clique com o botão direito no app em **Aplicativos → Abrir** (ou libere em *Ajustes do Sistema → Privacidade e Segurança → Abrir Mesmo Assim*).
4. O Plex Curator fica discretamente na **barra de menus (Menu Bar)** no topo da tela, com suporte nativo a **LaunchAgent** (*Iniciar com o macOS*), detecção nativa de **VPN (`utun`/`scutil`)**, discos locais **APFS/HFS+/exFAT**, **Finder** e atualizações automáticas com verificação **SHA-256**.

> **Rodar direto do código-fonte no Mac (sem gerar `.dmg`):** dê um duplo clique em **`start_macos.command`** (ou execute `./start_macos.command` no Terminal). Ele cria automaticamente o ambiente Python isolado em `~/Library/Application Support/PlexCurator/.venv` e abre o app na barra de menus.

---

## Principais Recursos

- **Descoberta & Recomendações em Português do Brasil**:
  - **Home** com lançamentos recentes em destaque, *O que você está assistindo*, **Em Alta no Brasil & no Mundo**, **Top 10 Filmes**, **Top 10 Séries**, **Em Breve** (indicando estreia nos Cinemas ou VOD) e gêneros principais.
  - **Explorar** com rolagem infinita, filtros por gênero, nota mínima da crítica, *Para Você*, *Em Alta Agora* e *Imperdíveis de Todos os Tempos*.
  - Página de detalhes completa com sinopse, trailer oficial do YouTube, **notas clicáveis** (IMDb, Rotten Tomatoes Crítica/Audiência e TMDB), elenco, ficha técnica, críticas recentes (com veículo e avaliação), temporadas/episódios e títulos semelhantes.
- **Curadoria 4K HDR para TV Samsung**:
  - Prioriza **2160p HDR10+**, **HDR10** e **Híbrido HDR + DoVi** (compatível com TV Samsung via fallback HDR10).
  - **Bloqueia automaticamente** arquivos exclusivamente **Dolby Vision (`DoVi Only`)**.
  - Mostra as **3 melhores opções** ranqueadas (com opção de pular e escolher automaticamente a melhor nos Ajustes).
- **Motor Embutido `libtorrent` + Proteção de VPN**:
  - Usa o mesmo núcleo C++ do qBittorrent (`libtorrent`, TCP + uTP) embutido no aplicativo, com botões de **Pausar / Continuar**, **Trocar versão** e retomada automática após reinício do PC.
  - **Filtro estrito só-vídeo** (`default_dont_download`): jamais baixa `.exe`, `.lnk`, `.txt`, `.nfo` ou `sample`.
  - **Trava de VPN por socket**: vincula a interface de rede à VPN e pausa automaticamente caso a VPN desconecte.
- **Buffer Inteligente (+2 episódios) e Limpeza (+2 dias)**:
  - Em séries, inicia baixando apenas os **3 primeiros episódios**; a cada episódio assistido, baixa automaticamente **+2 episódios** subsequentes (avançando para a próxima temporada quando necessário).
  - Sugere liberar espaço de arquivos assistidos há mais de 2 dias na central de **Notificações & Limpeza**, agrupados por série/filme.
- **Seleção Inteligente de Discos Locais**:
  - Escolhe o melhor disco local da biblioteca Plex combinando **espaço livre** e **velocidade real de leitura/gravação** (NVMe/SSD/HDD).
  - Bloqueia estritamente discos de nuvem/rede (Google Drive, LucidLink, OneDrive, SMB).
- **Segurança & Atualizações Automáticas**:
  - Proteção contra DNS Rebinding, CSRF por sessão, `Content-Security-Policy` e verificação **SHA-256 obrigatória** antes de aplicar qualquer atualização do GitHub Releases.

---

## Desenvolvimento & Testes

```powershell
# Rodar testes automatizados
pytest -v

# Gerar novo instalador Windows (.exe + .zip + SHA256SUMS.txt)
python build_release.py
```

```bash
# macOS: rodar direto na barra de menus
chmod +x start_macos.command && ./start_macos.command

# macOS: gerar Plex Curator.app + instalador .dmg + .zip + SHA256SUMS
python3 build_macos.py
```

> **CI Automático para macOS:** o workflow [`.github/workflows/release-macos.yml`](.github/workflows/release-macos.yml) compila e testa automaticamente as versões **Apple Silicon (`arm64`)** e **Intel (`x86_64`)** diretamente nos runners `macos-14` e `macos-15-intel` do GitHub Actions (manual via *Actions → Run workflow* ou automático ao publicar uma tag `v*`).
