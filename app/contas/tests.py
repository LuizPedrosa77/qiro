from django.test import TestCase, Client
from contas.models import Usuario
from eventos.models import Parque, Evento
from senhas.models import Categoria, SenhaInscricao


class ClienteFluxoTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.parque = Parque.objects.create(
            nome='Parque Millany',
            cidade='Caruaru',
            estado='PE'
        )
        self.admin = Usuario.objects.create_user(
            username='admin_evento',
            password='testpassword',
            papel=Usuario.Papel.ADMIN
        )
        self.evento = Evento.objects.create(
            parque=self.parque,
            nome='1ª Grande Vaquejada Parque Millany',
            data_inicio='2026-11-09',
            data_fim='2026-11-12',
            status=Evento.Status.EM_ANDAMENTO,
            organizador=self.admin,
            premiacao_total=200000.00
        )
        self.categoria = Categoria.objects.create(
            evento=self.evento,
            nome_exibicao='Aspirante',
            tipo=Categoria.TipoCategoria.ASPIRANTE,
            valor_senha=500.00,
            valor_boi_tv=100.00,
            limite_senhas=75,
            pontos_para_bater=20
        )

    def test_tela_inicial_carrega_com_dois_botoes(self):
        """Verifica se a tela inicial carrega a vitrine de vaquejadas e botões oficiais conforme nova UI."""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'QUAL O ESTADO DA VAQUEJADA?')
        self.assertContains(response, 'COMPRAR SENHA')
        self.assertContains(response, 'Área restrita ao Parque')
        self.assertContains(response, 'Mais vaquejadas')
        self.assertContains(response, '1ª Grande Vaquejada Parque Millany')

    def test_cadastro_completo_vaqueiro(self):
        """Testa o cadastro completo com nome, cpf, data de nascimento, endereço e telefone."""
        dados = {
            'nome': 'João',
            'sobrenome': 'Silva Vaqueiro',
            'data_nascimento': '1995-05-15',
            'cpf': '123.456.789-01',
            'email': 'joao.vaqueiro@teste.com',
            'telefone': '(81) 98888-7777',
            'cep': '55000-000',
            'endereco': 'Rua do Parque',
            'numero': '100',
            'bairro': 'Centro',
            'cidade': 'Caruaru',
            'estado': 'PE',
            'senha': 'senhaForte123',
            'confirmar_senha': 'senhaForte123'
        }
        response = self.client.post('/cliente/cadastro/', data=dados)
        self.assertEqual(response.status_code, 302)  # Redireciona para /cliente/secretaria/
        
        user = Usuario.objects.get(email='joao.vaqueiro@teste.com')
        self.assertEqual(user.first_name, 'João')
        self.assertEqual(user.cpf, '12345678901')
        self.assertEqual(user.cidade, 'Caruaru')
        self.assertEqual(user.papel, Usuario.Papel.COMPETIDOR)

    def test_login_com_cpf_e_com_email(self):
        """Verifica se o vaqueiro consegue logar usando CPF ou usando E-mail."""
        user = Usuario.objects.create(
            username='carlos_vaq',
            first_name='Carlos',
            email='carlos@teste.com',
            cpf='98765432100',
            papel=Usuario.Papel.COMPETIDOR
        )
        user.set_password('senha123')
        user.save()

        # Login com E-mail
        res_email = self.client.post('/cliente/login/', {
            'identificador': 'carlos@teste.com',
            'senha': 'senha123'
        })
        self.assertEqual(res_email.status_code, 302)

        self.client.logout()

        # Login com CPF (com máscara)
        res_cpf = self.client.post('/cliente/login/', {
            'identificador': '987.654.321-00',
            'senha': 'senha123'
        })
        self.assertEqual(res_cpf.status_code, 302)

    def test_secretaria_e_compra_de_senha_do_cliente(self):
        """Testa o acesso à Secretaria e a compra de mais senhas pelo cliente logado."""
        vaqueiro = Usuario.objects.create(
            username='renan_vaq',
            first_name='Renan',
            email='renan@teste.com',
            cpf='11122233344',
            papel=Usuario.Papel.COMPETIDOR
        )
        vaqueiro.set_password('senha123')
        vaqueiro.save()

        self.client.login(username='renan@teste.com', password='senha123')

        # Secretaria (Visão geral com as 6 opções e modais)
        res_sec = self.client.get('/cliente/secretaria/')
        self.assertEqual(res_sec.status_code, 200)
        self.assertContains(res_sec, 'Resultado de BOI de TV')
        self.assertContains(res_sec, 'Senhas pendentes para correr')
        self.assertContains(res_sec, 'Senhas batidas')
        self.assertContains(res_sec, 'Rodízio atual')
        self.assertContains(res_sec, 'Horário de disputas')
        self.assertContains(res_sec, 'Estoque de premiação')
        self.assertContains(res_sec, 'modalResultadoBoiTv')
        self.assertContains(res_sec, 'modalEstoquePremiacao')

        # Compra de Senha
        res_compra = self.client.post('/cliente/comprar/', {
            'evento_id': str(self.evento.id),
            'categoria_id': str(self.categoria.id),
            'numero_senha': '155',
            'dia_corrida': 'Sexta',
            'cavalo_puxador': 'Tornado Ouro',
            'esteireiro': 'Junior',
            'cavalo_esteira': 'Prateado',
            'representacao': 'Haras Renan',
            'tem_boi_tv': 'on'
        })
        self.assertEqual(res_compra.status_code, 302)

        # Verifica se a senha foi salva com Boi de TV (+ R$ 100)
        senha = SenhaInscricao.objects.get(vaqueiro_puxador=vaqueiro)
        self.assertTrue(senha.tem_boi_tv)
        self.assertEqual(senha.valor_total, 600.00)
        self.assertEqual(senha.cavalo_puxador.nome, 'Tornado Ouro')

    def test_hub_operacional_area_restrita(self):
        """Verifica se o Hub Operacional abre para ADM e equipe com os devidos cartões."""
        adm = Usuario.objects.create_superuser(
            username='adm_hub',
            email='adm_hub@qiro.com.br',
            password='senha_adm_hub',
            papel=Usuario.Papel.ADMIN
        )
        self.client.login(username='adm_hub', password='senha_adm_hub')
        res = self.client.get('/equipe/hub/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Console Operacional')
        self.assertContains(res, 'Cadastrar Nova Vaquejada')
        self.assertContains(res, 'Cabine de Locução')
        self.assertContains(res, 'Mesa de Julgamento')

    def test_tv_vaqueiro_removida_e_telao_limpo(self):
        """Verifica que a TV Vaqueiro foi removida (404) e o Telão está limpo de botões de teste."""
        # 1. TV Vaqueiro removida
        res_tv = self.client.get('/tv-vaqueiro/')
        self.assertEqual(res_tv.status_code, 404)

        # 2. Telão Limpo
        res_telao = self.client.get('/publico/ao-vivo/')
        self.assertEqual(res_telao.status_code, 200)
        self.assertContains(res_telao, 'AO VIVO NA PISTA')
        # Garante que os botões de atalho de desenvolvedor NÃO estão no telão público
        self.assertNotContains(res_telao, '🤠 Vaqueiro')
        self.assertNotContains(res_telao, 'Rodízio Atual')

    def test_infra_locks_redis_e_status(self):
        """Verifica locks de senha no cache/Redis e diagnóstico de infraestrutura."""
        from app.infra import adquirir_lock_senha, liberar_lock_senha, verificar_status_infra
        from django.core.management import call_command
        from io import StringIO

        cat_id = self.categoria.id
        # Primeiro usuário adquire lock da senha 15
        self.assertTrue(adquirir_lock_senha(cat_id, 15, 'user_1', ttl_segundos=60))
        # Mesmo usuário pode renovar
        self.assertTrue(adquirir_lock_senha(cat_id, 15, 'user_1', ttl_segundos=60))
        # Outro usuário é bloqueado
        self.assertFalse(adquirir_lock_senha(cat_id, 15, 'user_2', ttl_segundos=60))
        # Outro usuário não pode liberar o lock alheio
        self.assertFalse(liberar_lock_senha(cat_id, 15, 'user_2'))
        # Dono original libera e user_2 consegue adquirir
        self.assertTrue(liberar_lock_senha(cat_id, 15, 'user_1'))
        self.assertTrue(adquirir_lock_senha(cat_id, 15, 'user_2', ttl_segundos=60))
        liberar_lock_senha(cat_id, 15, 'user_2')

        status = verificar_status_infra()
        self.assertTrue(status['postgres']['ok'])
        self.assertIn('redis', status)
        self.assertIn('minio', status)

        out = StringIO()
        call_command('inicializar_infra', '--nao-falhar', stdout=out)
        self.assertIn('[POSTGRES] OK', out.getvalue())

    def test_minio_garantir_bucket_e_url_publica(self):
        """Verifica criação de bucket MinIO com política pública e geração de URL S3 HTTPS."""
        from unittest.mock import MagicMock, patch
        from botocore.exceptions import ClientError
        from storages.backends.s3 import S3Storage
        from app.infra import garantir_bucket_minio

        fake_client = MagicMock()
        fake_client.head_bucket.side_effect = ClientError(
            {'Error': {'Code': '404', 'Message': 'Not Found'}},
            'HeadBucket',
        )

        with patch('app.infra.obter_cliente_minio', return_value=fake_client):
            res = garantir_bucket_minio(aplicar_politica_publica=True)

        self.assertTrue(res['criado'])
        self.assertEqual(res['bucket'], 'qiro-media')
        fake_client.create_bucket.assert_called_once_with(Bucket='qiro-media')
        fake_client.put_bucket_policy.assert_called_once()

        with self.settings(
            AWS_ACCESS_KEY_ID='hubnexusai',
            AWS_SECRET_ACCESS_KEY='hub123nexusai',
            AWS_STORAGE_BUCKET_NAME='qiro-media',
            AWS_S3_ENDPOINT_URL='http://minio:9000',
            AWS_S3_CUSTOM_DOMAIN='s3.testedev.online/qiro-media',
            AWS_S3_URL_PROTOCOL='https:',
            AWS_QUERYSTRING_AUTH=False,
            AWS_S3_ADDRESSING_STYLE='path',
        ):
            storage = S3Storage()
            self.assertEqual(
                storage.url('perfis/vaqueiro.jpg'),
                'https://s3.testedev.online/qiro-media/perfis/vaqueiro.jpg',
            )

    def test_recuperar_senha_telas_login_e_redefinicao_token_e_codigo(self):
        """Verifica links nas telas de login e o fluxo completo de recuperação via token e via código OTP."""
        from django.core import mail
        from django.core.cache import cache
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        usuario_teste = Usuario.objects.create_user(
            username='vaqueiro_recuperacao',
            email='vaqueiro_rec@qiro.com.br',
            cpf='11122233344',
            telefone='(81) 98888-0000',
            password='senha123',
            papel=Usuario.Papel.COMPETIDOR,
        )

        # 1. Telas de login exibem a opção de recuperar senha
        res_cli = self.client.get('/cliente/login/')
        self.assertEqual(res_cli.status_code, 200)
        self.assertContains(res_cli, 'Esqueci minha senha')
        self.assertContains(res_cli, '/cliente/recuperar-senha/')

        res_eq = self.client.get('/equipe/login/')
        self.assertEqual(res_eq.status_code, 200)
        self.assertContains(res_eq, 'Esqueci minha senha')

        # 2. Solicitação de recuperação por CPF dispara e-mail e grava OTP em cache
        res_rec = self.client.post('/cliente/recuperar-senha/', data={
            'identificador': '111.222.333-44'
        })
        self.assertEqual(res_rec.status_code, 200)
        self.assertContains(res_rec, 'Solicitação registrada!')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('QIRO — Recuperação de Senha', mail.outbox[0].subject)

        otp_data = cache.get(f"qiro:reset_otp:{usuario_teste.pk}")
        self.assertIsNotNone(otp_data)
        self.assertIn('codigo_hash', otp_data)
        # O OTP é intencionalmente armazenado apenas como hash; o teste substitui
        # o valor por um código controlado sem expor o segredo real.
        from django.contrib.auth.hashers import make_password
        codigo = '482731'
        cache.set(f"qiro:reset_otp:{usuario_teste.pk}", {'codigo_hash': make_password(codigo), 'tentativas': 0}, timeout=900)

        # 3. Redefinição via código OTP inválido não altera senha
        res_cod_err = self.client.post('/cliente/recuperar-senha/codigo/', data={
            'identificador': '11122233344',
            'codigo': '000000' if codigo != '000000' else '999999',
            'nova_senha': 'nova_senha_errada',
            'confirmar_senha': 'nova_senha_errada',
        })
        self.assertEqual(res_cod_err.status_code, 200)
        usuario_teste.refresh_from_db()
        self.assertTrue(usuario_teste.check_password('senha123'))

        # 4. Redefinição via código OTP correto atualiza senha e redireciona para login
        res_cod_ok = self.client.post('/cliente/recuperar-senha/codigo/', data={
            'identificador': '11122233344',
            'codigo': codigo,
            'nova_senha': 'nova_senha_segura',
            'confirmar_senha': 'nova_senha_segura',
        })
        self.assertEqual(res_cod_ok.status_code, 302)
        usuario_teste.refresh_from_db()
        self.assertTrue(usuario_teste.check_password('nova_senha_segura'))
        self.assertIsNone(cache.get(f"qiro:reset_otp:{usuario_teste.pk}"))

        # 5. Redefinição via link com token criptográfico oficial
        uidb64 = urlsafe_base64_encode(force_bytes(usuario_teste.pk))
        token = default_token_generator.make_token(usuario_teste)
        res_tok = self.client.post(f'/cliente/redefinir-senha/{uidb64}/{token}/', data={
            'nova_senha': 'senha_via_link_123',
            'confirmar_senha': 'senha_via_link_123',
        })
        self.assertEqual(res_tok.status_code, 302)
        usuario_teste.refresh_from_db()
        self.assertTrue(usuario_teste.check_password('senha_via_link_123'))

        # Token já usado não pode ser reutilizado
        res_tok_reuso = self.client.get(f'/cliente/redefinir-senha/{uidb64}/{token}/')
        self.assertContains(res_tok_reuso, 'inválido ou já expirou')

    def test_cadastro_com_foto_upload_e_camera(self):
        """Verifica upload de foto no cadastro, captura via câmera (base64) e exibição no perfil."""
        import base64
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        def gerar_png_bytes():
            buf = BytesIO()
            Image.new('RGB', (120, 120), color=(200, 150, 50)).save(buf, format='PNG')
            return buf.getvalue()

        # 1. Tela de cadastro exibe opções de câmera e upload
        res_get = self.client.get('/cliente/cadastro/')
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'Tirar foto agora')
        self.assertContains(res_get, 'Enviar arquivo')

        # 2. Cadastro com upload de arquivo
        img_file = SimpleUploadedFile('minha_foto.png', gerar_png_bytes(), content_type='image/png')
        res_upload = self.client.post('/cliente/cadastro/', data={
            'nome': 'Ana',
            'sobrenome': 'Foto',
            'cpf': '55566677788',
            'data_nascimento': '1995-05-10',
            'email': 'ana_foto@qiro.com.br',
            'telefone': '(81) 99999-1111',
            'cep': '55000-000',
            'endereco': 'Rua Teste',
            'numero': '10',
            'bairro': 'Centro',
            'cidade': 'Caruaru',
            'estado': 'PE',
            'senha': 'senha_segura_123',
            'confirmar_senha': 'senha_segura_123',
            'foto_perfil': img_file,
        })
        self.assertEqual(res_upload.status_code, 302)
        u1 = Usuario.objects.get(email='ana_foto@qiro.com.br')
        self.assertTrue(bool(u1.foto_perfil.name))
        self.assertTrue(u1.foto_perfil.name.startswith('perfis/'))
        self.assertTrue(u1.foto_perfil.name.endswith('.jpg'))

        # Perfil carrega corretamente com foto e exibe avatar
        res_perfil = self.client.get('/cliente/perfil/')
        self.assertEqual(res_perfil.status_code, 200)
        self.assertContains(res_perfil, u1.foto_perfil.url)

        # Limpeza do arquivo de teste e logout
        u1.foto_perfil.delete(save=True)
        self.client.logout()

        # 3. Cadastro com foto capturada pela câmera (base64 data URL)
        b64_img = base64.b64encode(gerar_png_bytes()).decode('ascii')
        res_cam = self.client.post('/cliente/cadastro/', data={
            'nome': 'Bruno',
            'sobrenome': 'Camera',
            'cpf': '99988877766',
            'data_nascimento': '1992-08-20',
            'email': 'bruno_cam@qiro.com.br',
            'telefone': '(81) 98888-2222',
            'cep': '55000-000',
            'endereco': 'Rua Câmera',
            'numero': '20',
            'bairro': 'Centro',
            'cidade': 'Caruaru',
            'estado': 'PE',
            'senha': 'senha_segura_456',
            'confirmar_senha': 'senha_segura_456',
            'foto_camera_data': f'data:image/png;base64,{b64_img}',
        })
        self.assertEqual(res_cam.status_code, 302)
        u2 = Usuario.objects.get(email='bruno_cam@qiro.com.br')
        self.assertTrue(bool(u2.foto_perfil.name))
        self.assertTrue(u2.foto_perfil.name.endswith('.jpg'))
        u2.foto_perfil.delete(save=True)

    def test_ti_criar_todos_tipos_conta_e_isolamento_admin(self):
        """Verifica criação dos 6 tipos de conta pela área de TI e isolamento do ADM comum."""
        ti_user = Usuario.objects.create_superuser(
            username='ti_master',
            email='ti_master@qiro.com.br',
            password='senha_ti_master',
            papel=Usuario.Papel.ADMIN,
        )
        self.client.login(username='ti_master', password='senha_ti_master')

        # 1. TI vê os cards técnicos no Hub
        res_hub_ti = self.client.get('/equipe/hub/')
        self.assertEqual(res_hub_ti.status_code, 200)
        self.assertContains(res_hub_ti, 'Criar & Gerenciar Contas')
        self.assertContains(res_hub_ti, 'Gestão de Usuários')
        self.assertContains(res_hub_ti, 'Webhooks & Automações')

        # 2. Cria todos os 6 tipos de conta
        contas_esperadas = [
            ('TI', 'novo_ti', Usuario.Papel.ADMIN, True, True),
            ('ADMIN', 'novo_admin', Usuario.Papel.ADMIN, False, False),
            ('COORDENADOR', 'novo_coord', Usuario.Papel.COORDENADOR, False, False),
            ('JUIZ', 'novo_juiz', Usuario.Papel.JUIZ, False, False),
            ('LOCUTOR', 'novo_locutor', Usuario.Papel.LOCUTOR, False, False),
            ('COMPETIDOR', 'novo_vaqueiro', Usuario.Papel.COMPETIDOR, False, False),
        ]

        for tipo, uname, papel_esp, staff_esp, super_esp in contas_esperadas:
            res = self.client.post('/equipe/ti/contas/', data={
                'tipo_conta': tipo,
                'username': uname,
                'first_name': f'Nome {tipo}',
                'email': f'{uname}@qiro.com.br',
                'senha': 'senha_criada_123',
                'confirmar_senha': 'senha_criada_123',
            })
            self.assertEqual(res.status_code, 302)
            u = Usuario.objects.get(username=uname)
            self.assertEqual(u.papel, papel_esp)
            self.assertEqual(u.is_staff, staff_esp)
            self.assertEqual(u.is_superuser, super_esp)
            self.assertTrue(u.is_active)
            self.assertTrue(u.check_password('senha_criada_123'))

        # 3. Administrador comum (sócio) NÃO vê ferramentas de TI e é bloqueado nas rotas técnicas
        self.client.logout()
        self.client.login(username='novo_admin', password='senha_criada_123')
        res_hub_adm = self.client.get('/equipe/hub/')
        self.assertEqual(res_hub_adm.status_code, 200)
        self.assertContains(res_hub_adm, 'Cadastrar Nova Vaquejada')
        self.assertNotContains(res_hub_adm, 'Criar & Gerenciar Contas')
        self.assertNotContains(res_hub_adm, 'Gestão de Usuários')
        self.assertNotContains(res_hub_adm, 'Webhooks & Automações')

        res_ti_negado = self.client.get('/equipe/ti/contas/')
        self.assertEqual(res_ti_negado.status_code, 302)
        res_wh_negado = self.client.get('/senhas/integracoes/webhook/')
        self.assertEqual(res_wh_negado.status_code, 302)

        # Administrador comum não consegue alterar tipo de conta
        vaqueiro = Usuario.objects.get(username='novo_vaqueiro')
        res_alt_negado = self.client.post(f'/equipe/ti/contas/{vaqueiro.pk}/alterar-tipo/', data={
            'tipo_conta': 'TI',
        })
        self.assertEqual(res_alt_negado.status_code, 302)
        vaqueiro.refresh_from_db()
        self.assertEqual(vaqueiro.papel, Usuario.Papel.COMPETIDOR)
        self.assertFalse(vaqueiro.is_superuser)

        # 4. TI promove vaqueiro -> Juiz -> Locutor -> Coordenador -> Admin -> TI
        self.client.logout()
        self.client.login(username='ti_master', password='senha_ti_master')
        transicoes = [
            ('JUIZ', Usuario.Papel.JUIZ, False, False),
            ('LOCUTOR', Usuario.Papel.LOCUTOR, False, False),
            ('COORDENADOR', Usuario.Papel.COORDENADOR, False, False),
            ('ADMIN', Usuario.Papel.ADMIN, False, False),
            ('TI', Usuario.Papel.ADMIN, True, True),
        ]
        for tipo, papel_esp, staff_esp, super_esp in transicoes:
            res_alt = self.client.post(f'/equipe/ti/contas/{vaqueiro.pk}/alterar-tipo/', data={
                'tipo_conta': tipo,
            })
            self.assertEqual(res_alt.status_code, 302)
            vaqueiro.refresh_from_db()
            self.assertEqual(vaqueiro.papel, papel_esp)
            self.assertEqual(vaqueiro.is_staff, staff_esp)
            self.assertEqual(vaqueiro.is_superuser, super_esp)

        # 5. Conta TI logada não pode rebaixar a si mesma
        res_auto = self.client.post(f'/equipe/ti/contas/{ti_user.pk}/alterar-tipo/', data={
            'tipo_conta': 'COMPETIDOR',
        })
        self.assertEqual(res_auto.status_code, 302)
        ti_user.refresh_from_db()
        self.assertTrue(ti_user.is_staff)
        self.assertTrue(ti_user.is_superuser)
