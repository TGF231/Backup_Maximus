"""Dumps de banco pelas ferramentas nativas de cada SGBD.

Firebird  -> gbak -b -g -t
SQLServer -> sqlcmd + BACKUP DATABASE ... WITH COPY_ONLY
MySQL     -> mysqldump --single-transaction

Usar a ferramenta nativa é intencional: garante integridade transacional do
dump, que uma cópia bruta dos arquivos de dados não daria.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
from dataclasses import dataclass

from .config import BackupItem, ItemType
from . import logger, util


#: Credenciais padrão do Firebird. SYSDBA/masterkey é o par que vem de fábrica
#: e que a esmagadora maioria das instalações mantém — inclusive o PDV que
#: este programa nasceu para copiar. Exigir que fossem digitadas significava
#: um backup que falha na madrugada por um campo em branco, e o campo em
#: branco já era a intenção de "usar o padrão".
FIREBIRD_USER_PADRAO = "SYSDBA"
FIREBIRD_SENHA_PADRAO = "masterkey"


def firebird_credenciais(item) -> tuple[str, str]:
    """(usuário, senha) do item, completados com o padrão do Firebird."""
    return (item.user or FIREBIRD_USER_PADRAO,
            item.password or FIREBIRD_SENHA_PADRAO)


def senha_ilegivel(item) -> str:
    """Aviso quando há senha gravada que esta conta não decifra, ou ''.

    Substituir por `masterkey` nesse caso seria o pior dos mundos: o backup
    falharia por autenticação e o relatório culparia o banco, quando o
    problema é a conta do Windows que gravou a senha.
    """
    from .config import secret_ilegivel
    if not secret_ilegivel(item.password_enc):
        return ""
    return (f"A senha gravada para '{item.name}' foi cifrada por outro "
            f"usuario do Windows e nao pode ser lida por este. Reabra as "
            f"configuracoes com o mesmo usuario que executa o backup e "
            f"digite a senha de novo.")


def _search_tool(exe: str, extra_dirs: list[str]) -> str:
    for directory in extra_dirs:
        candidate = os.path.join(directory, exe)
        if os.path.isfile(candidate):
            return candidate
    return shutil.which(exe) or ""


def find_tool(item: BackupItem) -> str:
    """Localiza a ferramenta do tipo, respeitando item.tool_path."""
    if item.tool_path and os.path.isfile(item.tool_path):
        return item.tool_path

    if item.type is ItemType.FIREBIRD:
        roots = glob.glob(r"C:\Program Files\Firebird\*") + \
                glob.glob(r"C:\Program Files (x86)\Firebird\*")
        # Firebird 2.5 mantém o gbak em <raiz>\bin; 3.0+ também na raiz.
        dirs = [os.path.join(r, "bin") for r in roots] + roots
        return _search_tool("gbak.exe", dirs)

    if item.type is ItemType.SQLSERVER:
        return sqlcmd_local()

    if item.type is ItemType.MYSQL:
        roots = glob.glob(r"C:\Program Files\MySQL\*") + glob.glob(r"C:\Program Files\MariaDB*")
        return _search_tool("mysqldump.exe", [os.path.join(r, "bin") for r in roots])

    return ""


def _firebird(item: BackupItem, out_file: str) -> tuple[bool, str]:
    gbak = find_tool(item)
    if not gbak:
        return False, "gbak.exe nao encontrado. Informe o caminho no campo 'Ferramenta' do item."

    # Conexão HOST[/porta]:ALIAS — o mesmo LOCALHOST:PDVEXPRESSO do script antigo.
    conn = item.source
    if item.host:
        conn = item.host + (f"/{item.port}" if item.port else "") + f":{item.source}"

    if os.path.isfile(out_file):
        try:
            os.unlink(out_file)
        except OSError:
            pass

    aviso = senha_ilegivel(item)
    if aviso:
        return False, aviso
    usuario, senha = firebird_credenciais(item)
    args = [gbak, "-b", "-g", "-t", conn, out_file,
            "-user", usuario, "-password", senha]

    code, out = util.run_process(args)
    if code != 0 or not os.path.isfile(out_file):
        return False, f"gbak falhou (rc={code}): {util.truncate(out)}"
    return True, ""


# ------------------------------------------------------------- SQL Server
def sqlcmd_local() -> str:
    """O sqlcmd mais novo instalado: ODBC 18/17 antes do 11, 64 antes de 32 bits.

    O go-sqlcmd (C:\\Program Files\\SqlCmd) entra no fim: aceita os mesmos
    parâmetros usados aqui.
    """
    dirs: list[str] = []
    for pf in (r"C:\Program Files", r"C:\Program Files (x86)"):
        raiz = os.path.join(pf, "Microsoft SQL Server")
        odbc = sorted(glob.glob(os.path.join(raiz, "Client SDK", "ODBC", "*")), reverse=True)
        versoes = sorted(glob.glob(os.path.join(raiz, "[0-9]*")), reverse=True)
        dirs += [os.path.join(r, "Tools", "Binn") for r in odbc + versoes]
    dirs.append(r"C:\Program Files\SqlCmd")
    return _search_tool("sqlcmd.exe", dirs)


def instancias_sql_locais() -> list[str]:
    r"""Instâncias do SQL Server instaladas neste computador, pelo registro.

    "MSSQLSERVER" é a instância padrão (endereço só `localhost`); as outras são
    nomeadas (`localhost\NOME`). Lê as duas visões do registro porque um
    SQL Server de 32 bits num Windows de 64 grava na outra.
    """
    try:
        import winreg
    except ImportError:
        return []
    achadas: list[str] = []
    chave = r"SOFTWARE\Microsoft\Microsoft SQL Server\Instance Names\SQL"
    for visao in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, chave, 0,
                                winreg.KEY_READ | visao) as k:
                i = 0
                while True:
                    try:
                        nome = winreg.EnumValue(k, i)[0]
                    except OSError:
                        break
                    if nome not in achadas:
                        achadas.append(nome)
                    i += 1
        except OSError:
            continue
    return achadas


def endereco_sql(nome_instancia: str, host: str = "localhost") -> str:
    """Como o sqlcmd chama a instância: a padrão não leva o nome."""
    if nome_instancia.upper() == "MSSQLSERVER":
        return host
    return host + "\\" + nome_instancia


def _servidores_sql(item: BackupItem) -> list[str]:
    """Endereços a tentar, na ordem.

    Com porta, o sqlcmd vai direto por TCP naquela porta. O SQL Server Express
    e as instâncias nomeadas usam porta dinâmica — ou nem têm TCP ligado — e
    aí a tentativa só expira ("O tempo limite do logon expirou"). Por isso,
    se houver porta, tenta-se também sem ela: o cliente do SQL Server resolve
    a instância pelo SQL Browser ou por memória compartilhada.
    """
    base = item.host.strip() or "localhost"
    if item.port.strip():
        return [f"{base},{item.port.strip()}", base]
    return [base]


#: Saída de consulta para ler no programa: sem cabeçalho, sem espaços de coluna.
_SO_DADOS = ["-h", "-1", "-W"]


def _sqlcmd(item: BackupItem, tool: str, query: str,
            timeout: float | None = None,
            extra: list[str] | None = None) -> tuple[int, str, str]:
    """Roda a consulta tentando cada endereço. Devolve (código, saída, endereço)."""
    code, out, usado = 1, "", ""
    for servidor in _servidores_sql(item):
        args = [tool, "-S", servidor, "-b", "-l", "15", *(extra or []), "-Q", query]
        args += (["-U", item.user, "-P", item.password] if item.user else ["-E"])
        code, out = util.run_process(args, timeout=timeout)
        usado = servidor
        if code == 0:
            break
    return code, out, usado


def _dica_sql(item: BackupItem, usado: str) -> str:
    """O que fazer quando nenhum endereço respondeu."""
    partes = []
    if item.port.strip():
        partes.append(f"Tentado com a porta {item.port.strip()} e sem ela.")
    locais = instancias_sql_locais()
    host = (item.host.strip() or "localhost")
    local = host.split("\\")[0].lower() in ("localhost", ".", "(local)", "127.0.0.1")
    if local and locais:
        nomes = ", ".join(endereco_sql(n) for n in locais)
        partes.append(f"Instâncias neste computador: {nomes}. Use uma delas em Servidor.")
    else:
        partes.append("Confira o nome da instância (ex.: SERVIDOR\\SQLEXPRESS) e se o "
                      "serviço SQL Server está em execução.")
    return " ".join(partes)


def _sqlserver(item: BackupItem, out_file: str) -> tuple[bool, str]:
    sqlcmd = find_tool(item)
    if not sqlcmd:
        return False, ("sqlcmd.exe nao encontrado. Instale as SQL Server Command Line "
                       "Utilities ou informe o caminho no item.")

    if os.path.isfile(out_file):
        try:
            os.unlink(out_file)
        except OSError:
            pass

    # O BACKUP roda dentro do serviço do SQL Server, com a conta do serviço
    # (NT Service\MSSQL$...), não com a de quem executa o programa. Essa conta
    # quase nunca escreve na pasta de montagem — erro 3201, "Acesso negado".
    # A pasta é liberada para ela uma vez e o BACKUP é repetido.
    code, out, usado = _sqlcmd(item, sqlcmd, _backup_sql(item, out_file))
    if code == 0 and os.path.isfile(out_file):
        return True, ""
    if "3201" in out:
        ok, erro = _sqlserver_liberando_a_pasta(item, sqlcmd, out_file)
        if ok:
            return True, ""
        out = erro
    return False, (f"sqlcmd/BACKUP DATABASE falhou em {usado} (rc={code}): "
                   f"{util.truncate(out)} {_dica_sql(item, usado)}").strip()


def _backup_sql(item: BackupItem, arquivo: str) -> str:
    database = item.source.replace("]", "]]")
    target = arquivo.replace("'", "''")
    return (f"BACKUP DATABASE [{database}] TO DISK=N'{target}' "
            f"WITH COPY_ONLY, INIT, CHECKSUM")


#: Conta que roda o serviço do SQL Server: é ela que grava o .bak.
_CONTA_SERVICO_SQL = (
    "SET NOCOUNT ON; SELECT service_account FROM sys.dm_server_services "
    "WHERE filename LIKE '%sqlservr.exe%'")


def _conta_servico_sql(item: BackupItem, sqlcmd: str) -> str:
    code, out, _ = _sqlcmd(item, sqlcmd, _CONTA_SERVICO_SQL, timeout=60, extra=_SO_DADOS)
    linhas = [l.strip() for l in out.splitlines() if l.strip()]
    if code == 0 and linhas:
        conta = linhas[-1]
        # icacls não conhece o nome que o SCM usa para o sistema local.
        return "*S-1-5-18" if conta.lower() in ("localsystem", ".\\localsystem") else conta
    # Sem permissão para a DMV: a conta virtual padrão desde o 2012.
    nome = item.host.strip().split("\\")[1] if "\\" in item.host else "MSSQLSERVER"
    return "NT Service\\" + _servico_sql(nome)


def _sqlserver_liberando_a_pasta(item: BackupItem, sqlcmd: str,
                                 out_file: str) -> tuple[bool, str]:
    """Dá à conta do serviço escrita na pasta do dump e repete o BACKUP.

    A pasta é da montagem, criada por este programa — quem a criou pode
    mudar a permissão dela sem ser administrador. O arquivo herda a
    permissão da pasta, então o programa continua lendo e apagando o .bak.
    """
    pasta = os.path.dirname(out_file)
    conta = _conta_servico_sql(item, sqlcmd)
    code, out = util.run_process(
        ["icacls", pasta, "/grant", f"{conta}:(OI)(CI)M"], timeout=60)
    if code != 0:
        return False, (f"a conta do serviço ({conta}) não tem acesso a {pasta}, e "
                       f"não foi possível liberá-la: {util.truncate(out, 200)}")
    logger.info(f"  {conta} liberada para gravar em {pasta}")
    code, out, _ = _sqlcmd(item, sqlcmd, _backup_sql(item, out_file))
    if code != 0 or not os.path.isfile(out_file):
        return False, out
    return True, ""


@dataclass
class BancoSql:
    """Um banco de usuário numa instância do SQL Server deste computador."""
    nome: str
    servidor: str          # endereço para o sqlcmd: localhost\SQL2019
    estado: str            # ONLINE, OFFLINE, RESTORING...
    tamanho: int = 0
    arquivo: str = ""      # .mdf principal

    @property
    def online(self) -> bool:
        return self.estado == "ONLINE"

    @property
    def status(self) -> str:
        return util.format_bytes(self.tamanho) if self.online else self.estado.lower()


def _servico_sql(nome_instancia: str) -> str:
    return "MSSQLSERVER" if nome_instancia.upper() == "MSSQLSERVER" \
        else f"MSSQL${nome_instancia}"


def servico_rodando(servico: str) -> bool:
    # "4  RUNNING" sai em inglês mesmo no Windows em português.
    code, out = util.run_process(["sc", "query", servico], timeout=15)
    return code == 0 and re.search(r"\b4\s+RUNNING", out) is not None


_BANCOS_SQL = (
    # COLLATE: o catálogo e o banco master podem ter collations diferentes,
    # e concatenar as colunas sem isso dá "Cannot resolve collation conflict".
    "SET NOCOUNT ON; SELECT d.name COLLATE DATABASE_DEFAULT + '|' + "
    "d.state_desc COLLATE DATABASE_DEFAULT + '|' + "
    "CAST(SUM(CAST(f.size AS bigint)) * 8192 AS varchar(20)) + '|' + "
    "ISNULL(MIN(CASE WHEN f.type = 0 THEN f.physical_name END) "
    "COLLATE DATABASE_DEFAULT, '') "
    "FROM sys.databases d JOIN sys.master_files f ON f.database_id = d.database_id "
    "WHERE d.database_id > 4 GROUP BY d.name, d.state_desc ORDER BY d.name")


def arquivos_sql_anexados() -> set[str]:
    """Todo .mdf/.ndf/.ldf em uso pelas instâncias locais em execução.

    Serve à busca no disco: arquivo anexado já sai pela detecção do SQL
    Server, e copiá-lo com o serviço rodando daria um arquivo inconsistente.
    """
    usados: set[str] = set()
    tool = sqlcmd_local()
    if not tool:
        return usados
    for nome in instancias_sql_locais():
        if not servico_rodando(_servico_sql(nome)):
            continue
        item = BackupItem(type=ItemType.SQLSERVER, host=endereco_sql(nome))
        code, out, _ = _sqlcmd(item, tool, "SET NOCOUNT ON; SELECT physical_name "
                               "FROM sys.master_files", timeout=60, extra=_SO_DADOS)
        if code == 0:
            usados |= {os.path.normcase(os.path.normpath(l.strip()))
                       for l in out.splitlines() if l.strip()}
    return usados


def descobrir_sql() -> tuple[list[BancoSql], list[str]]:
    """Bancos das instâncias locais. Devolve (bancos, avisos por instância).

    Instância com o serviço parado não é consultada — esperar o tempo limite
    do logon em cada uma deixaria a tela parada sem motivo.
    """
    bancos: list[BancoSql] = []
    avisos: list[str] = []
    instancias = instancias_sql_locais()
    if not instancias:
        return bancos, avisos
    tool = sqlcmd_local()
    if not tool:
        return bancos, ["sqlcmd.exe não encontrado — instale as SQL Server "
                        "Command Line Utilities"]
    for nome in instancias:
        servidor = endereco_sql(nome)
        if not servico_rodando(_servico_sql(nome)):
            avisos.append(f"{servidor}: serviço parado")
            continue
        item = BackupItem(type=ItemType.SQLSERVER, host=servidor)
        code, out, _ = _sqlcmd(item, tool, _BANCOS_SQL, timeout=60, extra=_SO_DADOS)
        if code != 0:
            avisos.append(f"{servidor}: {util.truncate(out, 160)}")
            continue
        for linha in out.splitlines():
            partes = linha.strip().split("|")
            if len(partes) != 4:
                continue
            nome_bd, estado, tamanho, arquivo = partes
            bancos.append(BancoSql(nome_bd, servidor, estado,
                                   int(tamanho) if tamanho.isdigit() else 0,
                                   os.path.normpath(arquivo) if arquivo else ""))
        logger.info(f"SQL Server {servidor}: {sum(b.servidor == servidor for b in bancos)} banco(s)")
    return bancos, avisos


def _mysql(item: BackupItem, out_file: str) -> tuple[bool, str]:
    mysqldump = find_tool(item)
    if not mysqldump:
        return False, "mysqldump.exe nao encontrado. Informe o caminho no item."

    args = [mysqldump, "--single-transaction", "--routines", "--triggers", "--events",
            f"--result-file={out_file}"]
    if item.host:
        args += ["-h", item.host]
    if item.port:
        args += ["-P", item.port]
    if item.user:
        args += ["-u", item.user]
    password = item.password
    if password:
        args.append(f"--password={password}")
    args.append(item.source)

    code, out = util.run_process(args)
    if code != 0 or not os.path.isfile(out_file):
        return False, f"mysqldump falhou (rc={code}): {util.truncate(out)}"
    return True, ""


def dump_database(item: BackupItem, target_dir: str) -> tuple[bool, str, str]:
    """Gera o dump em target_dir. Devolve (ok, caminho_do_arquivo, erro)."""
    try:
        os.makedirs(target_dir, exist_ok=True)
    except OSError as exc:
        return False, "", f"Nao foi possivel criar {target_dir}: {exc}"

    out_file = os.path.join(target_dir, item.dump_filename())
    handler = {
        ItemType.FIREBIRD: _firebird,
        ItemType.SQLSERVER: _sqlserver,
        ItemType.MYSQL: _mysql,
    }.get(item.type)

    if handler is None:
        return False, "", "dump_database chamado para um tipo que nao e banco de dados."

    ok, err = handler(item, out_file)
    return ok, (out_file if ok else ""), err


def test_connection(item: BackupItem) -> tuple[bool, str]:
    """Valida credenciais sem gerar dump — para o botão 'Testar conexão'."""
    tool = find_tool(item)
    if not tool:
        return False, f"Ferramenta do tipo {item.type.label} nao encontrada."

    if item.type is ItemType.FIREBIRD:
        conn = item.source
        if item.host:
            conn = item.host + (f"/{item.port}" if item.port else "") + f":{item.source}"
        # gstat -h lê apenas o cabeçalho do banco: autentica sem tocar nos dados.
        gstat = os.path.join(os.path.dirname(tool), "gstat.exe")
        if os.path.isfile(gstat):
            usuario, senha = firebird_credenciais(item)
            args = [gstat, "-h", conn, "-user", usuario, "-password", senha]
            code, out = util.run_process(args, timeout=30)
            return (code == 0), ("Conexao OK" if code == 0 else util.truncate(out, 300))
        return True, "gstat.exe nao encontrado; gbak localizado em " + tool

    if item.type is ItemType.SQLSERVER:
        code, out, usado = _sqlcmd(item, tool, "SELECT 1", timeout=30)
        if code == 0:
            if item.port.strip() and usado != _servidores_sql(item)[0]:
                return True, (f"Conexão OK em {usado}, sem a porta {item.port.strip()}: "
                              "nessa porta o servidor não responde. Apague a porta "
                              "do item para o backup não perder tempo com ela.")
            return True, f"Conexão OK em {usado}."
        # A dica vem primeiro: a caixa de mensagem corta o texto longo, e a
        # saída do sqlcmd é longa e genérica.
        return False, (_dica_sql(item, usado) + "\n\n"
                       + util.truncate(out, 300)).strip()

    if item.type is ItemType.MYSQL:
        args = [tool, "--no-data", "--result-file=NUL"]
        if item.host:
            args += ["-h", item.host]
        if item.port:
            args += ["-P", item.port]
        if item.user:
            args += ["-u", item.user]
        if item.password:
            args.append(f"--password={item.password}")
        args.append(item.source)
        code, out = util.run_process(args, timeout=30)
        return (code == 0), ("Conexao OK" if code == 0 else util.truncate(out, 300))

    return False, "Tipo sem teste de conexao."
