# Banco de dados: Postgres em VM na cota grátis

O banco é um Postgres 16 com pgvector rodando num container, numa VM `e2-micro` do Compute Engine. Ele substituiu o Cloud SQL, que custava cerca de US$ 9,40 por mês mesmo parado (US$ 0,0105 por hora mais US$ 0,17 por GB-mês de SSD). A VM cabe na cota grátis do Google, então o custo do banco é perto de zero.

A troca tem um preço: o Cloud SQL fazia backup, atualização e rede por nós. Agora isso é nosso, e este documento diz como cuidar de cada parte.

## Como as peças se encaixam

```
Cloud Run (api, jobs migrate e ingest)
   |  Direct VPC egress, só tráfego para IP privado
   v
VPC "chatbot", sub-rede 10.10.0.0/24
   |  firewall: 5432 só vindo da própria sub-rede
   v
VM chatbot-db (e2-micro, COS, sem IP externo), IP interno fixo 10.10.0.10
   |- disco de boot 10 GB (pd-standard), descartável
   |- disco de dados 20 GB (pd-standard), guarda o Postgres, com prevent_destroy
   |- container pgvector/pgvector, iniciado por systemd
   '- timer diário: pg_dump para gs://<projeto>-db-backups (14 dias)
```

| Peça | Arquivo |
|---|---|
| VPC, sub-rede, firewall | `infra/network.tf` |
| VM, discos, IP interno, cloud-init | `infra/db.tf` |
| Bucket de backup | `infra/backups.tf` |
| Scripts e units systemd que rodam na VM | `infra/db/` |
| Senha, `database-url` | `infra/secrets.tf` |
| Service account `chatbot-db` e permissões | `infra/iam.tf` |

A VM usa Container-Optimized OS (COS) e `cloud-init`. O agente antigo de containers (konlet, a chave `gce-container-declaration`) está obsoleto, e a documentação do Google manda usar `cloud-init` ou um script com `docker run` ([create-configure-instance](https://docs.cloud.google.com/container-optimized-os/docs/how-to/create-configure-instance)).

Como o COS reaplica o `cloud-init` a cada boot e o `/etc` não é persistente, os arquivos de `infra/db/` são escritos de novo em todo boot e o `systemd` é iniciado por `runcmd`. É por isso que não existe `systemctl enable`.

### Quem alcança o banco

- O Cloud Run, pela VPC, na porta 5432 (regra `chatbot-allow-postgres-from-subnet`).
- Você, pelo Identity-Aware Proxy (IAP), nas portas 22 e 5432 (regra `chatbot-allow-iap-to-db`). O IAP confere o IAM antes de abrir o túnel: só quem tem `roles/iap.tunnelResourceAccessor` passa. O dono do projeto já tem.
- Mais ninguém. A VM não tem IP externo, e o Postgres exige senha para qualquer conexão que não venha de dentro do próprio container.

O papel `chatbot` é superusuário do Postgres dentro do container, porque a migração inicial roda `CREATE EXTENSION vector`, e a extensão não é marcada como confiável. Isso não amplia o acesso de fora (firewall e senha continuam valendo), mas uma falha de injeção de SQL na API teria mais alcance do que teria com um papel comum. Separar um papel sem superusuário para a API é um próximo passo possível.

A senha do banco fica no Secret Manager (`db-password`). A VM busca o valor no boot, com o token do servidor de metadados, e grava num arquivo em `tmpfs` (`/run/chatbot-db`). Ela nunca aparece nos metadados da instância nem no `user-data`, que o planner do CI (só `roles/viewer`) consegue ler.

## Regras da cota grátis

Quebrar qualquer uma gera cobrança. O `infra/db.tf` tem uma `precondition` que derruba o `plan` se as constantes saírem destas regras, e o `infra/tests/db.tftest.hcl` confere as mesmas coisas sem tocar na nuvem (`terraform -chdir=infra test`).

| Regra | Por quê | Fonte |
|---|---|---|
| Uma VM `e2-micro` não preemptível, em `us-west1`, `us-central1` ou `us-east1` | só essa combinação é grátis. Uma segunda `e2-micro` divide as mesmas horas | [free-cloud-features](https://docs.cloud.google.com/free/docs/free-cloud-features) |
| Discos `pd-standard`, 30 GB no total do projeto (10 de boot + 20 de dados) | `pd-balanced` e `pd-ssd` são cobrados, e o 31º GB também | idem |
| Nenhum snapshot nem imagem de máquina | o armazenamento deles é cobrado. O backup vai para o Cloud Storage | |
| Sem IP externo (`db_external_ip = false`, o padrão) | O motivo é segurança, não custo: banco sem endereço público não pode ser atacado pela internet. Pelo Cloud Billing Catalog (SKU "External IP Charge on a Standard VM"), as primeiras 744 horas por mês, por conta de billing, custam US$ 0, então um IP também sairia de graça. A página de preços de rede descreve a franquia de outro jeito; vale o que o faturamento aplica | Cloud Billing Catalog API, consultada em 2026-12-05 |
| Bucket de backup em `us-central1`, `us-east1` ou `us-west1`, até 5 GB | a cota grátis do Cloud Storage vale só nessas regiões | [free-cloud-features](https://docs.cloud.google.com/free/docs/free-cloud-features) |

Se algum dia você precisar do IP externo, `db_external_ip = true` faz a VM puxar a imagem direto do Docker Hub e dispensa o repositório remoto do Artifact Registry. Mostra no `plan` o custo extra que você está aceitando.

### O que ainda pode gerar cobrança

| Item | Quando passa a custar | Observação |
|---|---|---|
| Tráfego de saída da VM para a internet | acima de 1 GB por mês (América do Norte) | o tráfego do dia a dia (backup para o Cloud Storage na mesma região, dumps pequenos pelo túnel) é irrelevante. Exportar gigabytes pelo túnel IAP conta |
| Tráfego entre zonas | US$ 0,01 por GiB entre VMs de zonas diferentes da mesma região | o Cloud Run pode estar em outra zona que a VM. São respostas de SQL, centavos por mês |
| Bucket de backup | acima de 5 GB-mês | com 14 dias de retenção, passa se um dump tiver mais de uns 350 MB. A política de soft delete está desligada de propósito, porque o soft delete (7 dias por padrão) cobra o objeto apagado |
| Repositório remoto do Docker Hub | acima de 0,5 GB de armazenamento no Artifact Registry da conta | a imagem tem cerca de 154 MB, mas o limite é somado com as imagens da `api` e do `web`. Acima do limite, US$ 0,10 por GB-mês ([pricing](https://cloud.google.com/artifact-registry/pricing)) |
| Cloud Run com Direct VPC egress | nada além do que o Cloud Run já cobra | não existe conector pago (o Serverless VPC Access cobra como VMs ligadas o mês inteiro) |

O orçamento do projeto (alerta em 50%, 90% e 100%) continua valendo e mede o gasto bruto.

## Acessar a VM por SSH (via IAP)

Defina duas variáveis para os comandos abaixo (os valores estão em `terraform.tfvars` e nas saídas `db_zone`):

```bash
PROJECT=<id do projeto>
ZONE=us-central1-a
```

```bash
gcloud compute ssh chatbot-db --project "$PROJECT" --zone "$ZONE" --tunnel-through-iap
```

`--tunnel-through-iap` faz o SSH passar pelo IAP, porque a VM não tem IP externo. O login usa OS Login (suas credenciais do Google, sem chave SSH colada nos metadados). Na primeira vez o `gcloud` cria uma chave local e a registra para você. O papel Owner do projeto já cobre o login de administrador (`sudo`) e o túnel. Para outra pessoa, são necessários `roles/compute.osAdminLogin` e `roles/iap.tunnelResourceAccessor`.

## Conferir o container

Dentro da VM:

```bash
sudo systemctl status chatbot-postgres.service          # estado do serviço
sudo journalctl -u chatbot-postgres.service -n 100 --no-pager   # o que o boot fez (disco, senha, pull)
sudo docker ps                                          # o container chatbot-postgres deve estar Up
sudo docker logs chatbot-postgres --tail 50             # log do próprio Postgres
sudo docker exec chatbot-postgres pg_isready -U chatbot -d chatbot
sudo docker exec -it chatbot-postgres psql -U chatbot -d chatbot   # shell SQL, sem senha (socket local)
```

Depois de criar ou recriar a VM, o banco leva de 1 a 3 minutos para subir: o primeiro boot formata o disco (só se ele estiver em branco), busca a senha, puxa a imagem e inicializa o cluster. O `journalctl` mostra em que passo está.

Os logs ficam só no `journald` da VM. O agente de logging do COS vem desligado por padrão e a service account `chatbot-db` não tem `roles/logging.logWriter`, de propósito. Se isso incomodar, ligue `google-logging-enabled` nos metadados e dê esse papel à service account.

## Acessar o banco do seu notebook (criar chave de API, rodar psql)

Tarefas de administração, como `chatbot criar-chave`, rodam no seu notebook por um túnel IAP. A chave aparece só no seu terminal. Rodar isso num job do Cloud Run jogaria a chave no Cloud Logging.

Terminal 1, abre o túnel e fica aberto:

```bash
gcloud compute start-iap-tunnel chatbot-db 5432 --project "$PROJECT" --zone "$ZONE" --local-host-port=localhost:5437
```

O comando liga a porta 5437 do seu notebook à 5432 da VM, passando pelo IAP. A porta local é livre, só não pode ser uma que outro projeto já use.

Terminal 2, dentro de `backend/`:

```bash
DB_PASSWORD="$(gcloud secrets versions access latest --secret=db-password --project "$PROJECT")"
umask 077 && mkdir -p ~/.config/chatbot-diarios
DATABASE_URL="postgresql+psycopg://chatbot:${DB_PASSWORD}@localhost:5437/chatbot" \
  uv run chatbot criar-chave --nome postman > ~/.config/chatbot-diarios/postman.key
```

A senha vem do Secret Manager para uma variável do shell e não é impressa. O `criar-chave` escreve só a chave na saída padrão e manda o aviso para a saída de erro. Com o `>`, a chave vai direto para um arquivo que só o seu usuário lê (`umask 077`), sem aparecer na tela nem na conversa com um agente. O banco guarda apenas o hash, então esse arquivo é a única cópia da chave.

Para um `psql` interativo no mesmo túnel, se você tem o cliente instalado: `PGPASSWORD="$DB_PASSWORD" psql -h localhost -p 5437 -U chatbot chatbot`. Sem o cliente, use a função `pgclient` da seção "Restaurar um backup".

O IAP derruba a sessão depois de uma hora parada, e não serve para transferir volume grande de dados ([doc](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding)).

### Chave do site no Secret Manager

O serviço `web` (tarefa I4) recebe a chave do cliente `web` pelo segredo `api-key-web`, como a variável `BACKEND_API_KEY`. O Terraform cria o segredo sem valor, porque a chave nasce no banco. Depois de criar o cliente `web` como acima:

```bash
tr -d '\n' < ~/.config/chatbot-diarios/web.key \
  | gcloud secrets versions add api-key-web --project "$PROJECT" --data-file=-
shred -u ~/.config/chatbot-diarios/web.key
```

O `tr` tira a quebra de linha do fim do arquivo. Sem ele, a quebra entra no valor do segredo e o cabeçalho `Authorization` do site fica inválido. Depois do `shred`, a única cópia da chave fica no Secret Manager, e quem precisar dela lê com `gcloud secrets versions access latest --secret=api-key-web`.

Custo: o Secret Manager não cobra as 6 primeiras versões ativas do mês, e um segredo com replicação automática conta como uma localização (Cloud Billing Catalog, SKU "Secret version replica storage", e a página de preços). Os três segredos do projeto, com uma versão cada, ficam dentro disso.

## Backup

Um timer do systemd (`chatbot-db-backup.timer`) roda todo dia às 05:00 UTC, que é 02:00 em São Paulo, o mesmo horário que o Cloud SQL usava. O script `infra/db/backup.sh`:

1. roda `pg_dump --format=custom` dentro do container (socket local, sem senha em linha de comando);
2. confere o arquivo com `pg_restore --list`. Dump que o `pg_restore` não consegue ler vira erro, não backup;
3. envia para `gs://<projeto>-db-backups/chatbot-AAAAMMDDTHHMMSSZ.dump` com a service account `chatbot-db`.

Essa service account só tem `roles/storage.objectCreator` no bucket: cria objetos, mas não lê, não sobrescreve nem apaga. Uma VM comprometida não destrói os backups. Quem apaga é a regra de ciclo de vida do bucket, depois de 14 dias.

### Rodar um backup agora

Dentro da VM:

```bash
sudo systemctl start chatbot-db-backup.service
sudo journalctl -u chatbot-db-backup.service -n 20 --no-pager
systemctl list-timers chatbot-db-backup.timer     # próxima execução
```

Do seu notebook, para ver os arquivos:

```bash
gcloud storage ls -l "gs://${PROJECT}-db-backups/"
```

Se o timer falhar, o único sinal é o `journalctl` da VM e a ausência de arquivo novo no bucket. Olhe o bucket de vez em quando. Não há alerta automático.

## Restaurar um backup

Dois cenários, do mais seguro ao mais pesado. Antes de qualquer um, baixe o dump no notebook:

```bash
gcloud storage cp "gs://${PROJECT}-db-backups/chatbot-<data>.dump" .
```

A VM não consegue ler o bucket (só criar objetos), por isso a restauração é feita do seu notebook, pelo túnel da seção anterior (terminal 1 aberto, `DB_PASSWORD` definido). O cliente do Postgres roda num container, então não precisa instalar nada. Em Linux, `--network host` faz o container enxergar o `localhost:5437` do túnel. Rode estes comandos na pasta onde o dump foi baixado:

```bash
PGIMG=pgvector/pgvector:0.8.7-pg16-bookworm   # a mesma versão do servidor (postgres_image_tag)
pgclient() {
  PGPASSWORD="$DB_PASSWORD" docker run --rm --network host -e PGPASSWORD -v "$PWD:/dump:ro" "$PGIMG" "$@"
}
```

`pgclient` é uma função de shell (funciona em bash e zsh): cada chamada sobe um container descartável com o cliente do Postgres, repassa a senha por variável de ambiente (ela não aparece na linha de comando) e monta a pasta atual em `/dump`.

### 1. Restaurar num banco novo, para conferir (não mexe no banco real)

```bash
pgclient createdb --host localhost --port 5437 --username chatbot --template template0 chatbot_restore
pgclient pg_restore --host localhost --port 5437 --username chatbot --dbname chatbot_restore --exit-on-error /dump/chatbot-<data>.dump
pgclient psql --host localhost --port 5437 --username chatbot --dbname chatbot_restore -c "select count(*) from diarios"
```

Quando acabar: `pgclient dropdb --host localhost --port 5437 --username chatbot chatbot_restore`.

### 2. Substituir o banco real

Só faça isso se o banco real estiver perdido ou corrompido. Tudo que entrou depois do backup se perde.

1. Pause o agendador da ingestão (`gcloud scheduler jobs pause ingest-daily --location us-central1`) e tire a API do ar ou aceite erros durante o processo.
2. Apague e recrie o banco, e restaure:

```bash
pgclient psql --host localhost --port 5437 --username chatbot --dbname postgres \
  -c "DROP DATABASE chatbot WITH (FORCE)" -c "CREATE DATABASE chatbot"
pgclient pg_restore --host localhost --port 5437 --username chatbot --dbname chatbot --exit-on-error /dump/chatbot-<data>.dump
```

3. Retome o agendador (`gcloud scheduler jobs resume ingest-daily --location us-central1`).

O dump traz o schema, a extensão `vector`, os dados e a tabela `alembic_version`, então o `migrate` seguinte não tenta recriar nada.

### Se o disco de dados for perdido

O `prevent_destroy` bloqueia a exclusão pelo Terraform, mas não protege contra `gcloud compute disks delete`. Se acontecer, um novo `apply` cria um disco em branco e a VM o formata sozinha (só porque ele está mesmo em branco, ver `ensure_filesystem` em `infra/db/lib.sh`). Em seguida rode o job `migrate` e restaure o último dump como no cenário 2. As tabelas `diarios`, `chunks` e `licitacoes` também podem ser refeitas por `chatbot ingest backfill`. Conversas, mensagens e chaves de API (`api_clients`) só existem no banco: vêm do backup, ou as chaves são criadas de novo.

## Trocar a versão do Postgres ou do pgvector

A imagem é fixada numa tag exata (`postgres_image_tag` em `infra/variables.tf`, hoje `0.8.7-pg16-bookworm`). Nada atualiza sozinho.

Para subir de versão dentro do Postgres 16:

1. Veja as tags em <https://hub.docker.com/r/pgvector/pgvector/tags>. O formato é `<versão do pgvector>-pg16-<debian>`.
2. Rode um backup manual (seção acima).
3. Mude o `default` da variável num PR. O `plan` mostra a troca do `terraform_data.db_config` e a substituição da VM.
4. No merge, o pipeline recria a VM. O disco de dados continua o mesmo, e o banco fica fora do ar por 1 a 3 minutos. O job `migrate` do deploy pode falhar nesse intervalo: rode o workflow de novo (`gh workflow run deploy-hml.yml --ref master`).
5. Se o pgvector mudou de versão, atualize a extensão dentro do banco (a extensão instalada não muda sozinha): `ALTER EXTENSION vector UPDATE;`, num `psql` pelo túnel. Confira com `select extversion from pg_extension where extname = 'vector'`.

Para trocar a versão **maior** do Postgres (16 para 17) não basta mudar a tag: o diretório de dados não é compatível e o container recusa subir. O caminho é backup, VM nova com disco de dados novo e restauração do dump. A variável tem uma validação que só aceita `pg16`, de propósito, para essa troca não acontecer por acidente.

A tag de uma imagem pode ser reconstruída pelo mantenedor (por exemplo, para uma correção de segurança no Debian). Para travar o conteúdo exato, use a forma com digest em `local.postgres_upstream_image` (`pgvector/pgvector:<tag>@sha256:<digest>`).

## Atualizar o sistema operacional (COS)

O Google corrige o COS publicando imagens novas na família `cos-stable`. Uma VM em funcionamento não se atualiza sozinha, e o Terraform ignora de propósito a troca da imagem (`ignore_changes`), para uma imagem nova não recriar a VM sem você pedir.

Para aplicar as correções, recrie a VM. Do seu notebook, com o estado remoto configurado, dentro de `infra/`:

```bash
terraform plan -replace=google_compute_instance.db
terraform apply -replace=google_compute_instance.db
```

O `-replace` força a troca da VM, que nasce com a imagem mais nova da família. O disco de dados é reanexado, e o banco volta em 1 a 3 minutos. Faça isso uma vez por mês ou quando sair uma correção de segurança relevante. Faça um backup manual antes.

## Trocar a senha do banco

A senha do papel `chatbot` dentro do Postgres é definida uma única vez, quando o diretório de dados é criado. Mudar só o segredo quebra o login. A ordem certa:

1. `terraform apply -replace=random_password.db` (no notebook, com o estado remoto). Isso grava a senha nova em `db-password` e em `database-url`.
2. Ainda no notebook, aplique a senha nova no banco, pelo SSH via IAP:

```bash
NEW="$(gcloud secrets versions access latest --secret=db-password --project "$PROJECT")"
printf "ALTER ROLE chatbot PASSWORD '%s';\n" "$NEW" | \
  gcloud compute ssh chatbot-db --project "$PROJECT" --zone "$ZONE" --tunnel-through-iap \
  --command "sudo docker exec -i chatbot-postgres psql -U chatbot -d chatbot"
```

A senha só tem letras e números, então o `printf` não precisa de escape. Entre os passos 1 e 2, as instâncias novas do Cloud Run já usam a senha nova e falham no login. Faça os dois passos em sequência.

## O que recria a VM

Qualquer mudança em `infra/db/*`, em `postgres_image_tag` ou em `db_external_ip` muda o `cloud-init`, e o `terraform_data.db_config` força a troca da VM (o `cloud-init` só roda no boot, então editar os metadados no lugar não aplicaria nada). Os dados estão no disco separado e não são afetados. O custo é o intervalo sem banco, de 1 a 3 minutos, durante o qual o job `migrate` do pipeline pode falhar. Mudar o tipo de máquina, a service account ou a rede é feito no lugar, parando a VM por instantes.

## Primeiro apply

O `infra/` é aplicado uma vez na sua máquina antes de o pipeline assumir (ver `infra/CI.md`). Esse apply cria a VPC, o disco, a VM e o bucket, e habilita as APIs `compute.googleapis.com` e `iap.googleapis.com`. Habilitar a API do Compute faz o Google criar a rede `default`, com as regras `default-allow-ssh` e `default-allow-rdp` abertas para a internet. Nada roda nessa rede (a VM usa a `chatbot`), então ela é inofensiva, mas se quiser removê-la:

```bash
gcloud compute firewall-rules list --filter="network:default" --project "$PROJECT"
# apague as regras listadas e depois:
gcloud compute networks delete default --project "$PROJECT"
```

Se o apply falhar logo no começo com erro de API ainda desabilitada, espere um minuto e rode de novo: o Terraform só cria o que faltou. Depois do apply, espere o banco subir (seção "Conferir o container") antes de rodar o `migrate`.
