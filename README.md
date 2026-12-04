# Mosaico

[![Versão](https://img.shields.io/github/v/release/shovelcheco2/mosaico?label=vers%C3%A3o)](https://github.com/shovelcheco2/mosaico/releases/latest)
[![Plataforma](https://img.shields.io/badge/plataforma-Linux-informational)](#requisitos)
[![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)](LICENSE)

Slideshow de fotos e vídeos para Linux que mostra várias mídias de uma pasta
ao mesmo tempo, lado a lado, sem cortar nenhuma.

![Mosaico com cinco mídias na tela](docs/mosaico.jpg)

- Fotos e vídeos na mesma sequência
- Quantidade de mídias na tela automática ou fixa (1 a 16)
- Modo de uma mídia por vez
- Ordem por nome ou aleatória, com subpastas
- Tela cheia sem controles nem cursor
- Feito em Python com GTK 4 e libadwaita, num arquivo só

| Uma por vez | Controles |
| --- | --- |
| ![Uma mídia por vez](docs/apresentacao.jpg) | ![Barra de controles](docs/controles.jpg) |

## Instalação

```bash
curl -fsSL https://raw.githubusercontent.com/shovelcheco2/mosaico/main/instalar.sh | bash
```

Instala em `~/.local`, sem `sudo`. Se faltar alguma dependência, o script
mostra o comando de instalação para Ubuntu, Debian, Fedora ou Arch. Rode de
novo para atualizar.

Pelo release: baixe o **Source code (tar.gz)** em
[Releases](https://github.com/shovelcheco2/mosaico/releases/latest) e rode:

```bash
tar xzf mosaico-*.tar.gz
cd mosaico-*/
./instalar.sh
```

Pelo repositório:

```bash
git clone https://github.com/shovelcheco2/mosaico.git
cd mosaico
./instalar.sh
```

Sem instalar: `/usr/bin/python3 mosaico.py [pasta]` (o Python do sistema; o de um conda ou venv não tem o GTK)

Desinstalar: `./instalar.sh --remover`, ou
`curl -fsSL https://raw.githubusercontent.com/shovelcheco2/mosaico/main/instalar.sh | bash -s -- --remover`.
As preferências em `~/.config/mosaico` ficam.

### Requisitos

Python 3.10+, GTK 4.12+, libadwaita 1.5+ (Ubuntu 24.04, Debian 13, Fedora 40
ou mais novos) e os plugins do GStreamer dos formatos de vídeo que você usa.

| Distro          | Dependências |
| --------------- | ------------ |
| Ubuntu / Debian | `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav` |
| Fedora          | `sudo dnf install python3-gobject gtk4 libadwaita gstreamer1-plugins-good gstreamer1-plugins-bad-free gstreamer1-libav` |
| Arch            | `sudo pacman -S python-gobject gtk4 libadwaita gst-plugins-good gst-plugins-bad gst-libav` |

## Uso

Escolha uma pasta no botão da janela, arraste uma pasta para ela ou passe o
caminho no terminal:

```bash
mosaico ~/Imagens/Viagem
```

A última pasta aberta é reaberta na próxima vez.

### Sequência

Cada mídia na tela troca sozinha quando termina, sem esperar as outras. Fotos
ficam 6 segundos (mude com `+` e `-`). Vídeos tocam até o fim.

`→` e `←` (ou a roda do mouse) trocam a tela inteira pelo próximo grupo ou
pelo anterior.

No fim da pasta, volta para o começo. Com **Repetir** desligado no menu, pausa.
Arquivos que não abrem são pulados.

### Quantidade na tela

O número ao lado do botão de mosaico. Em 0 (padrão), o Mosaico escolhe até 9
mídias conforme o formato delas e o tamanho da janela, sem deixar nenhuma
pequena demais, e recalcula quando a janela muda. De 1 a 16, a quantidade é
fixa. As teclas `1` a `9` fazem o mesmo.

Clique duplo numa mídia mostra só ela.

### Áudio

Só um vídeo toca som por vez. O ícone de alto-falante ao lado do nome mostra
qual. A escolha segue esta ordem:

1. O vídeo em que você clicou
2. O que já estava tocando
3. O primeiro da tela

Vídeos sem áudio são ignorados. Quando o vídeo com som termina, o próximo
vídeo com áudio na tela assume. `M` deixa tudo mudo.

### Controles

A barra de baixo tem, da esquerda para a direita: anterior, pausar, próximo,
modo mosaico, quantidade na tela, segundos por foto, aleatório, mudo, nome dos
arquivos, barra de progresso e posição na pasta. Ela some após 3 segundos sem
mexer o mouse (em tela cheia, o cursor também).

| Tecla        | Ação                           |
| ------------ | ------------------------------ |
| `Espaço`     | Pausar / continuar             |
| `←` / `→`    | Grupo anterior / próximo       |
| `F`, `F11`   | Tela cheia                     |
| `Esc`        | Sair da tela cheia             |
| `G`          | Modo mosaico                   |
| `1` a `9`    | Quantidade na tela             |
| `0`          | Quantidade automática          |
| `+` / `-`    | Segundos por foto              |
| `S`          | Aleatório                      |
| `M`          | Mudo                           |
| `I`          | Nome dos arquivos              |
| `T`          | Barra de progresso             |
| `O`          | Abrir pasta                    |
| `?`          | Atalhos                        |
| `Q`          | Sair                           |
| Clique       | Escolher o vídeo com som       |
| Clique duplo | Mostrar só essa mídia          |

### Formatos

Fotos: JPEG, PNG, WebP, HEIC, AVIF, JPEG XL, TIFF, BMP, SVG e o que mais o
GdkPixbuf abrir.
Vídeos: MP4, MKV, WebM, MOV, AVI, WMV, GIF e o que mais o GStreamer tocar.

## Configuração

`~/.config/mosaico/config.json`, salvo automaticamente. A ordem quando o
aleatório está desligado só muda por lá, em `"sort"`: `"name"` (padrão),
`"mtime"` (mais recentes primeiro) ou `"size"` (maiores primeiro).

O comando `mosaico` usa o renderizador OpenGL do GTK porque o Vulkan trava em
algumas placas NVIDIA. Para usar outro: `GSK_RENDERER=vulkan mosaico`.

## Créditos

Desenvolvido com auxílio de ferramentas de IA.

Capturas de tela com fotos da NASA (domínio público) e trechos de
[Big Buck Bunny](https://peach.blender.org/) e [Sintel](https://durian.blender.org/)
(© Blender Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)).

## Licença

[MIT](LICENSE)
