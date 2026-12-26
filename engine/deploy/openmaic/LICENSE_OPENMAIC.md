# OpenMAIC（THU-MAIC）第三方组件许可与源码锚点

- **项目**：OpenMAIC — Multi-Agent Interactive Classroom（清华大学 MAIC 开源）
- **许可证**：GNU Affero General Public License v3.0（AGPL-3.0）
- **上游仓库**：<https://github.com/THU-MAIC/OpenMAIC>
- **本仓库集成方式**：独立 Docker 网络命名空间，仅通过 HTTP(S) 与 OneTake BFF 通信；**未**将 OpenMAIC 源码静态链接进 OneTake 二进制产物。
- **内部源码镜像**：（由运维填写 GitLab/Gitea 地址与 commit SHA，以满足 AGPL 网络交互用户可获取对应源码之义务）

## 修改记录

- 当前集成：**无**对 OpenMAIC 上游源码树的补丁；仅通过环境变量将 `OPENAI_BASE_URL` 指向 OneTake ` /api/gateway/openai/v1/chat/completions`。

## 版本锚点

- 部署时记录：`OPENMAIC_IMAGE` 或 `git rev-parse HEAD`（若 build 自源码）
