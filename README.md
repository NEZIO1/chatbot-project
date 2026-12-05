# Chatbot Project

Projeto de chatbot dividido em três partes:

- **frontend/** — interface do chat (React + Vite)
- **backend/** — API que recebe as mensagens e devolve a resposta (Node + Express)
- **agente** — lógica de IA/orquestração do chatbot, feita em conjunto, vive dentro do `backend/` por enquanto

## Como rodar

### Backend
```bash
cd backend
npm install
npm run dev
```
Sobe em `http://localhost:3001`.

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Sobe em `http://localhost:5173` e já está configurado para chamar a API em `http://localhost:3001`.

## Próximos passos

- [ ] Definir provedor/modelo de IA para o agente (ex: Anthropic Claude)
- [ ] Definir contrato da API entre frontend e backend (`/api/chat`)
- [ ] Adicionar autenticação, se necessário
- [ ] Deploy (frontend e backend)
