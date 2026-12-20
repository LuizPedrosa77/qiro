from django.test import TestCase, Client
from django.urls import reverse
from datetime import date, timedelta
from contas.models import Usuario
from eventos.models import Parque, Evento
from senhas.models import Categoria


class EventosETeamTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        
        # 1. Usuário ADM Supremo
        self.adm = Usuario.objects.create_superuser(
            username='adm.geral',
            email='adm@qiro.com.br',
            password='senha_segura_adm',
            papel=Usuario.Papel.ADMIN
        )

        # 2. Usuário Competidor Comum
        self.vaqueiro = Usuario.objects.create_user(
            username='vaqueiro.ze',
            email='ze@vaquejada.com',
            password='senha_vaqueiro',
            papel=Usuario.Papel.COMPETIDOR
        )

        # 3. Usuário Coordenador
        self.coordenador = Usuario.objects.create_user(
            username='dono.parque',
            email='dono@parque.com',
            password='senha_dono',
            papel=Usuario.Papel.COORDENADOR
        )

        # 4. Parque e Evento
        self.parque = Parque.objects.create(
            nome='Parque das Palmeiras',
            cidade='Lagarto',
            estado='SE'
        )

        self.evento = Evento.objects.create(
            parque=self.parque,
            nome='10ª Vaquejada de Lagarto',
            data_inicio=date.today(),
            data_fim=date.today() + timedelta(days=4),
            premiacao_total=300000.00,
            organizador=self.adm,
            status=Evento.Status.INSCRICOES
        )
        self.evento.coordenadores.add(self.coordenador)

    def test_catalogo_completo_vaquejadas_imagem_2(self):
        """Verifica se a tela /vaquejadas/ exibe o título VAQUEJADAS, busca e filtros."""
        res = self.client.get('/vaquejadas/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'VAQUEJADAS')
        self.assertContains(res, 'Digite qual vaquejada você procura')
        self.assertContains(res, 'TODOS ESTADOS')
        self.assertContains(res, '10ª Vaquejada de Lagarto')

    def test_bloqueio_cadastro_evento_para_competidor(self):
        """Competidor comum ou anônimo NÃO PODE acessar o cadastro de evento (exclusivo do ADM)."""
        # Anônimo
        res_anon = self.client.get('/eventos/cadastrar/')
        self.assertEqual(res_anon.status_code, 302)

        # Logado como competidor
        self.client.login(username='vaqueiro.ze', password='senha_vaqueiro')
        res_comp = self.client.get('/eventos/cadastrar/')
        self.assertEqual(res_comp.status_code, 302) # Redireciona com erro

    def test_adm_acessa_e_cadastra_evento_com_fichas_equipe(self):
        """ADM cria evento e aloca Coordenador, Locutor e Juiz salvando tudo no banco de dados."""
        self.client.login(username='adm.geral', password='senha_segura_adm')
        res_get = self.client.get('/eventos/cadastrar/')
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'FICHA 1')
        self.assertContains(res_get, 'FICHA 2')
        self.assertContains(res_get, 'FICHA 3')

        post_data = {
            'parque_id': self.parque.id,
            'nome_evento': '1ª Vaquejada do ADM',
            'circuito_chancela': 'Circuito PE/PB',
            'data_inicio': str(date.today()),
            'data_fim': str(date.today() + timedelta(days=3)),
            'premiacao_total': '150000',
            'preco_aberta': '900',
            'preco_amador': '700',
            'preco_aspirante': '500',
            'incluir_master': 'on',
            'nome_coord_novo': 'Coronel Manoel',
            'cpf_coord_novo': '999.888.777-66',
            'email_coord_novo': 'coronel@parque.com',
            'tel_coord_novo': '(87) 99999-0000',
            'nome_loc_novo': 'Locutor Zezinho',
            'email_loc_novo': 'zezinho@locucao.com',
            'nome_juiz_novo': 'Dr. Juiz Silva',
            'email_juiz_novo': 'juiz.silva@tribunal.com',
        }

        res_post = self.client.post('/eventos/cadastrar/', post_data, follow=True)
        self.assertEqual(res_post.status_code, 200)

        # Confere se o novo evento foi gerado
        evento_novo = Evento.objects.filter(nome='1ª Vaquejada do ADM').first()
        self.assertIsNotNone(evento_novo)

        # Confere se os 3 profissionais foram criados e vinculados no banco de dados
        self.assertTrue(evento_novo.coordenadores.filter(first_name='Coronel Manoel').exists())
        self.assertTrue(evento_novo.locutores.filter(first_name='Locutor Zezinho').exists())
        self.assertTrue(evento_novo.juizes.filter(first_name='Dr. Juiz Silva').exists())

    def test_coordenador_dashboard_privilegiado(self):
        """Coordenador acessa seu painel financeiro e de inscrições."""
        self.client.login(username='dono.parque', password='senha_dono')
        res = self.client.get('/coordenador/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'PAINEL DO COORDENADOR')
        self.assertContains(res, 'Visualização Privilegiada do Proprietário')
        self.assertContains(res, 'Faturamento Arrecadado')

    def test_adm_e_ti_listam_e_editam_evento_existente(self):
        """ADM comum e TI conseguem listar e editar eventos existentes; competidor é bloqueado."""
        # Competidor é bloqueado
        self.client.login(username='vaqueiro.ze', password='senha_vaqueiro')
        self.assertEqual(self.client.get('/eventos/gerenciar/').status_code, 302)
        self.assertEqual(self.client.get(f'/eventos/editar/{self.evento.id}/').status_code, 302)
        self.client.logout()

        # Administrador comum (não superuser) acessa /eventos/gerenciar/ e edita evento
        Usuario.objects.create_user(
            username='socio.adm',
            email='socio@qiro.com.br',
            password='senha_socio',
            papel=Usuario.Papel.ADMIN,
            is_staff=False,
            is_superuser=False,
        )
        self.client.login(username='socio.adm', password='senha_socio')
        res_lista = self.client.get('/eventos/gerenciar/')
        self.assertEqual(res_lista.status_code, 200)
        self.assertContains(res_lista, '10ª Vaquejada de Lagarto')

        res_get_edit = self.client.get(f'/eventos/editar/{self.evento.id}/')
        self.assertEqual(res_get_edit.status_code, 200)
        self.assertContains(res_get_edit, 'Editar Vaquejada: 10ª Vaquejada de Lagarto')

        res_post_edit = self.client.post(f'/eventos/editar/{self.evento.id}/', {
            'parque_id': str(self.parque.id),
            'nome_evento': '10ª Vaquejada de Lagarto — Atualizada',
            'circuito_chancela': 'Campeonato Portal',
            'data_inicio': str(date.today() + timedelta(days=1)),
            'data_fim': str(date.today() + timedelta(days=5)),
            'premiacao_total': '450000.00',
            'descricao': 'Programação atualizada pelo ADM.',
            'preco_aberta': '950',
            'preco_amador': '650',
            'preco_aspirante': '480',
            'incluir_master': 'on',
            'coordenador_existente_ids': [str(self.coordenador.id)],
        }, follow=True)
        self.assertEqual(res_post_edit.status_code, 200)

        self.evento.refresh_from_db()
        self.assertEqual(self.evento.nome, '10ª Vaquejada de Lagarto — Atualizada')
        self.assertEqual(self.evento.circuito_chancela, 'Campeonato Portal')
        self.assertEqual(float(self.evento.premiacao_total), 450000.00)
        self.assertEqual(self.evento.descricao, 'Programação atualizada pelo ADM.')
        self.assertEqual(float(self.evento.categorias.get(tipo=Categoria.TipoCategoria.ABERTA).valor_senha), 950.00)
        self.assertTrue(self.evento.coordenadores.filter(id=self.coordenador.id).exists())

        # Conta TI também acessa o Hub e vê o card de edição de eventos
        self.client.logout()
        self.client.login(username='adm.geral', password='senha_segura_adm')
        res_hub = self.client.get('/equipe/hub/')
        self.assertEqual(res_hub.status_code, 200)
        self.assertContains(res_hub, 'Gerenciar & Editar Eventos')
        self.assertContains(res_hub, '/eventos/gerenciar/')

    def test_evento_campos_completos_cartaz_status_edicao_e_regras(self):
        """Verifica criação e edição com edicao, status, banner_url, cartaz, exige_gta e permite_casadinha."""
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = BytesIO()
        Image.new('RGB', (200, 200), color=(30, 120, 60)).save(buf, format='PNG')
        cartaz_file = SimpleUploadedFile('cartaz.png', buf.getvalue(), content_type='image/png')

        self.client.login(username='adm.geral', password='senha_segura_adm')
        res_create = self.client.post('/eventos/cadastrar/', {
            'parque_id': str(self.parque.id),
            'nome_evento': 'Vaquejada Completa 2026',
            'edicao': '3ª Edição',
            'circuito_chancela': 'ABQM',
            'status': Evento.Status.RASCUNHO,
            'data_inicio': str(date.today()),
            'data_fim': str(date.today() + timedelta(days=2)),
            'premiacao_total': '200000',
            'banner_url': 'https://cdn.qiro.com/banner.jpg',
            'cartaz': cartaz_file,
            'preco_aberta': '800',
            'preco_amador': '600',
            'preco_aspirante': '450',
            # exige_gta e permite_casadinha omitidos => False
        }, follow=True)
        self.assertEqual(res_create.status_code, 200)

        ev = Evento.objects.get(nome='Vaquejada Completa 2026')
        self.assertEqual(ev.edicao, '3ª Edição')
        self.assertEqual(ev.status, Evento.Status.RASCUNHO)
        self.assertEqual(ev.banner_url, 'https://cdn.qiro.com/banner.jpg')
        self.assertFalse(ev.exige_gta)
        self.assertFalse(ev.permite_casadinha)
        self.assertTrue(ev.cartaz.name.startswith('cartazes/'))
        self.assertTrue(ev.cartaz.name.endswith('.jpg'))

        # Edição alterando status, regras e removendo cartaz
        res_edit = self.client.post(f'/eventos/editar/{ev.id}/', {
            'parque_id': str(self.parque.id),
            'nome_evento': 'Vaquejada Completa 2026',
            'edicao': '4ª Edição',
            'circuito_chancela': 'ABQM',
            'status': Evento.Status.EM_ANDAMENTO,
            'data_inicio': str(date.today()),
            'data_fim': str(date.today() + timedelta(days=2)),
            'premiacao_total': '250000',
            'banner_url': 'https://cdn.qiro.com/banner-v2.jpg',
            'exige_gta': 'on',
            'permite_casadinha': 'on',
            'remover_cartaz': '1',
            'preco_aberta': '800',
            'preco_amador': '600',
            'preco_aspirante': '450',
        }, follow=True)
        self.assertEqual(res_edit.status_code, 200)

        ev.refresh_from_db()
        self.assertEqual(ev.edicao, '4ª Edição')
        self.assertEqual(ev.status, Evento.Status.EM_ANDAMENTO)
        self.assertTrue(ev.exige_gta)
        self.assertTrue(ev.permite_casadinha)
        self.assertFalse(bool(ev.cartaz.name))

    def test_categorias_completas_com_boi_tv_limite_bois_e_pontos(self):
        """Verifica todas as 8 categorias com campos editáveis (valor_boi_tv, limite_senhas, bois e pontos)."""
        self.client.login(username='adm.geral', password='senha_segura_adm')

        # GET exibe todas as 8 categorias do sistema
        res_get = self.client.get('/eventos/cadastrar/')
        self.assertEqual(res_get.status_code, 200)
        for tipo, _ in Categoria.TipoCategoria.choices:
            self.assertContains(res_get, f'cat_ativa_{tipo}')
            self.assertContains(res_get, f'cat_tv_{tipo}')
            self.assertContains(res_get, f'cat_limite_{tipo}')
            self.assertContains(res_get, f'cat_bois_{tipo}')
            self.assertContains(res_get, f'cat_pontos_{tipo}')

        # Cria evento marcando Profissional, Feminina e Derby com valores e limites customizados
        post_data = {
            'parque_id': str(self.parque.id),
            'nome_evento': 'Vaquejada Todas Categorias',
            'data_inicio': str(date.today()),
            'data_fim': str(date.today() + timedelta(days=2)),
            'premiacao_total': '300000',
            'usar_categorias_completas': '1',
            'cat_ativa_PROFISSIONAL': 'on',
            'cat_nome_PROFISSIONAL': 'Profissional Especial',
            'cat_valor_PROFISSIONAL': '1200.00',
            'cat_tv_PROFISSIONAL': '150.00',
            'cat_limite_PROFISSIONAL': '120',
            'cat_bois_PROFISSIONAL': '3',
            'cat_pontos_PROFISSIONAL': '30',
            'cat_ativa_FEMININA': 'on',
            'cat_nome_FEMININA': 'Feminina Oficial',
            'cat_valor_FEMININA': '300.00',
            'cat_tv_FEMININA': '80.00',
            'cat_limite_FEMININA': '60',
            'cat_bois_FEMININA': '2',
            'cat_pontos_FEMININA': '20',
            'cat_ativa_DERBY': 'on',
            'cat_nome_DERBY': 'Derby Potro',
            'cat_valor_DERBY': '550.00',
            'cat_tv_DERBY': '75.00',
            'cat_limite_DERBY': '90',
            'cat_bois_DERBY': '2',
            'cat_pontos_DERBY': '20',
        }
        res_post = self.client.post('/eventos/cadastrar/', post_data, follow=True)
        self.assertEqual(res_post.status_code, 200)

        ev = Evento.objects.get(nome='Vaquejada Todas Categorias')
        prof = ev.categorias.get(tipo=Categoria.TipoCategoria.PROFISSIONAL)
        self.assertEqual(prof.nome_exibicao, 'Profissional Especial')
        self.assertEqual(float(prof.valor_senha), 1200.00)
        self.assertEqual(float(prof.valor_boi_tv), 150.00)
        self.assertEqual(prof.limite_senhas, 120)
        self.assertEqual(prof.bois_classificatoria, 3)
        self.assertEqual(prof.pontos_para_bater, 30)
        self.assertTrue(prof.ativo)

        fem = ev.categorias.get(tipo=Categoria.TipoCategoria.FEMININA)
        self.assertEqual(float(fem.valor_boi_tv), 80.00)
        self.assertEqual(fem.limite_senhas, 60)

        # Edição: altera limite e valor_boi_tv da Profissional e desativa Derby
        res_edit = self.client.post(f'/eventos/editar/{ev.id}/', {
            'parque_id': str(self.parque.id),
            'nome_evento': 'Vaquejada Todas Categorias',
            'data_inicio': str(date.today()),
            'data_fim': str(date.today() + timedelta(days=2)),
            'premiacao_total': '300000',
            'usar_categorias_completas': '1',
            'cat_ativa_PROFISSIONAL': 'on',
            'cat_nome_PROFISSIONAL': 'Profissional Especial',
            'cat_valor_PROFISSIONAL': '1300.00',
            'cat_tv_PROFISSIONAL': '200.00',
            'cat_limite_PROFISSIONAL': '150',
            'cat_bois_PROFISSIONAL': '4',
            'cat_pontos_PROFISSIONAL': '40',
            'cat_ativa_FEMININA': 'on',
            'cat_nome_FEMININA': 'Feminina Oficial',
            'cat_valor_FEMININA': '300.00',
            'cat_tv_FEMININA': '80.00',
            'cat_limite_FEMININA': '60',
            'cat_bois_FEMININA': '2',
            'cat_pontos_FEMININA': '20',
            # DERBY desmarcada => ativo=False
            'cat_nome_DERBY': 'Derby Potro',
            'cat_valor_DERBY': '550.00',
            'cat_tv_DERBY': '75.00',
            'cat_limite_DERBY': '90',
            'cat_bois_DERBY': '2',
            'cat_pontos_DERBY': '20',
        }, follow=True)
        self.assertEqual(res_edit.status_code, 200)

        prof.refresh_from_db()
        self.assertEqual(float(prof.valor_senha), 1300.00)
        self.assertEqual(float(prof.valor_boi_tv), 200.00)
        self.assertEqual(prof.limite_senhas, 150)
        self.assertEqual(prof.bois_classificatoria, 4)
        self.assertEqual(prof.pontos_para_bater, 40)

        derby = ev.categorias.get(tipo=Categoria.TipoCategoria.DERBY)
        self.assertFalse(derby.ativo)
