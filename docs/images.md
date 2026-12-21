# 배포 이미지와 해시

[README](../README.md) · [보관과 복원](operations.md#이미지-보관과-복원)

v1.0.1은 Linux amd64에서 아래 이미지로 검사했습니다. 사람이 버전을 읽을 때는 **태그**, 같은 내용인지 대조할 때는 **다이제스트**를 사용합니다. 화면에 보이는 Docker의 짧은 이미지 ID는 환경에 따라 이 목록과 다를 수 있습니다.

## 실행 이미지 6개

```bash
bash lab.sh images
docker compose ps
```

| 태그 | 레지스트리 다이제스트 |
| --- | --- |
| `shinkiho/vdi-k6-lab:1.0.1` | `sha256:bc69b41c5c3687b9d4a7663ae794b9aa44ded6fe8a315c0693ddd731cced6355` |
| `shinkiho/vdi-k6-browser:2.4.0-x11.1` | `sha256:35925d1359758b96015a66dc3f8990fdae7609eb0f400c8193502e059dd835c3` |
| `grafana/k6:2.4.0-with-browser` | `sha256:61192a56b64554ed96ef4c657cd936af5847a9335457299cf6d2d04122bb493a` |
| `grafana/grafana:13.4.0` | `sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2` |
| `prom/prometheus:v3.17.0` | `sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c` |
| `nginx:1.30.9-alpine` | `sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce` |

`2.4.0-with-browser`와 `2.4.0-x11.1`은 모두 k6 2.4.0, Chromium 156.0.8078.79 조합입니다. X11 빌드는 Xvfb 21.1.26, Openbox 3.6.1과 xdotool 4.20260303.1을 포함합니다. 브라우저 두 개는 `tools` 프로필이므로 포털만 실행할 때 상시 컨테이너 목록에 나타나지 않습니다.

## 빌드 전용 이미지

| 태그 | 레지스트리 다이제스트 |
| --- | --- |
| `python:3.12.16-slim` | `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14` |
| `docker:29.10.2-cli` | `sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439` |

[코어 이미지](../Dockerfile)는 Python 3.12.16과 Docker CLI 29.10.2를 사용합니다. [Python 패키지 목록](../requirements.txt)의 버전은 그대로 사용합니다. [X11 이미지](../Dockerfile.resize)는 공식 k6 브라우저 이미지에서 빌드합니다. 빌드 시 설치하는 OS 패키지는 저장소 상태에 따라 달라질 수 있으므로 같은 결과물이 필요하면 확인한 이미지를 보관하세요.

## 대조 방법

인터넷에 연결된 환경에서 `docker buildx`를 사용할 수 있다면 레지스트리의 `Digest`를 위 표와 비교합니다. 다중 플랫폼 이미지의 경우 최상위 이미지 인덱스의 값입니다.

```bash
bash lab.sh images | while read -r image; do
  echo "$image"
  docker buildx imagetools inspect "$image" | awk '/^Digest:/ {print $2; exit}'
done
```

이미지 태그는 다시 게시될 수 있습니다. 반입용 파일은 `sha256sum images.tar`로 따로 확인하세요. `load`는 태그 구성을 검사하며 파일 전체의 체크섬은 [복원 절차](operations.md#이미지-보관과-복원)에서 먼저 대조합니다.
