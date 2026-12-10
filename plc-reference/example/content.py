# -*- coding: utf-8 -*-
"""Пример содержания справки: вымышленный пресс с зажимом. Скопировать и заменить своими данными; поля — ../DATA.md.

Списки IO, EXCHANGE, ALARMS в настоящем проекте собирать из тех же файлов, что и программу (раскладка модулей, карта
обмена, тексты аварий панели), а не набирать второй раз."""
ST_DIR, OUT, KEY = 'plc', 'index.html', 'demo-press'
TITLE = ('Программа пресса (пример)', 'Press program (example)')
HEAD = ('Как устроена программа', 'How the program works')
LEAD = ('Вымышленный пресс: зажим держит деталь, ползун жмёт заданное время. Пример показывает, из чего собирается справка.',
        'An invented press: the clamp holds the part, the ram presses for a set time. The example shows what the page is built from.')
EXT = {'Panel': dict(text=('Панель', 'Panel'), x=90, y=200, info=('Команды, время прессования и показания.', 'Commands, press time and status.')),
       'Machine': dict(text=('Станок', 'Machine'), x=790, y=200, info=('Кнопки, датчики, клапаны.', 'Buttons, sensors, valves.'))}
TASK = ['Safety', 'Cycle', 'Alarms']
CASES = {'Cycle': ('PrStep', 1)}                       # POU: (переменная шага, который по счёту CASE в файле)
BLOCKS = {
    'Safety': dict(group='core', x=330, y=80, short=('Питание, ограждение, связь с панелью', 'Power, guard, panel link'), why=('первым: разрешение нужно циклу', 'first: the cycle needs the permission'), flow=['perm'],
                   does=(['Читает «Стоп», ограждение и напряжение.', 'Даёт разрешение работы PermRun.', 'Считает, сколько панель молчит.'], ['Reads Stop, guard and voltage.', 'Gives the run permission PermRun.', 'Counts the silence of the panel.'])),
    'Cycle': dict(group='seq', x=560, y=200, short=('Рабочий цикл', 'Work cycle'), why=('после разрешения', 'after the permission'), flow=['cycle'],
                  does=(['Ведёт цикл: зажим → пресс → назад.', 'Следит за временем шага.'], ['Runs clamp, press, back.', 'Watches the step time.'])),
    'Alarms': dict(group='core', x=330, y=320, short=('Аварии', 'Alarms'), why=('после всех причин', 'after all causes'), does=(['Запоминает аварию до квитирования.'], ['Latches the alarm until acknowledged.'])),
}
SYM = {'Tick100': ('Такт 100 мс', '100 ms tick'), 'StopReq': ('Запрос останова', 'Stop request'), 'PermRun': ('Работа разрешена', 'Run permitted'), 'HmiAge': ('Сколько молчит панель, 0,1 с', 'Silence of the panel, 0.1 s'),
       'TmoStep': ('Шаг идёт слишком долго', 'Step takes too long')}
MAIN_CHART, TRACE, STRIP = 'cycle', 'trace.json', '^Do_'
TRACE_NOTE = ('В примере записана вручную; в проекте — из прогона программы в модели.', 'Typed by hand in the example; in a project - from a model run of the program.')
FLAGS = {'guard': ('Ограждение контролируется', 'Guard monitored')}
CHARTS = {
    'cycle': dict(title=('Рабочий цикл', 'Work cycle'), lead=('Стрелки взяты из кода.', 'The arrows come from the code.'), case='Cycle', big=True, nodes=[
        (0, 0, 0, 'wait', ('Ждать «Пуск»', 'Wait for Start'), ('Клапаны выключены.', 'Valves off.'), dict(next=('«Пуск» и разрешение', 'Start and permission'))),
        (10, 0, 1, 'step', ('Зажим вперёд', 'Clamp forward'), ('Деталь прижата.', 'The part is clamped.'), dict(next=('датчик B1', 'sensor B1'))),
        (20, 0, 2, 'step', ('Пресс', 'Press'), ('Ползун жмёт заданное время.', 'The ram presses for the set time.'), dict(next=('SetPressT', 'SetPressT'))),
        (30, 0, 3, 'step', ('Ползун назад', 'Ram back'), ('Зажим держит, пока ползун не ушёл.', 'The clamp holds until the ram is back.'), dict(next=('датчик B2', 'sensor B2')))],
        labels={(30, 0): ('деталь готова', 'part done')}),
    'perm': dict(title=('Разрешение работы', 'Run permission'), lead=('Что должно быть выполнено до «Пуск».', 'What must be true before Start.'), nodes=[
        ('a', 0, 0, 'start', ('Напряжение K1', 'Voltage K1'), '', dict(code='Safety:1')), ('b', 0, 1, 'dec', ('Ограждение закрыто?', 'Guard closed?'), '', dict(code='Safety~PermRun :=~1')),
        ('c', 0, 2, 'end', ('PermRun = 1', 'PermRun = 1'), ''), ('x', 1, 1, 'bad', ('Цикл сброшен в 0', 'Cycle reset to 0'), '', dict(code='Cycle~IF NOT PermRun~3'))],
        edges=[('a', 'b'), ('b', 'c', ('да', 'yes')), ('b', 'x', ('нет', 'no'))]),
}
STATIONS = [dict(id='cab', text=('Шкаф', 'Cabinet'), info=('Встроенные входы и выходы ПЛК.', 'Built-in PLC inputs and outputs.'))]
MODULES = [dict(word='X0', station='cab', model='CPU DI', out=False), dict(word='Y0', station='cab', model='CPU DO', out=True)]
IO = [dict(word='X0', ch=i, out=False, sym=s, tag=s[3:], text=t, info=n) for i, (s, t, n) in enumerate([
    ('Di_S1', ('S1 Кнопка «Стоп»', 'S1 Stop button'), ('Нормально замкнута: обрыв провода = «Стоп».', 'Normally closed: a broken wire = Stop.')), ('Di_S2', ('S2 Кнопка «Пуск»', 'S2 Start button'), ''),
    ('Di_K1', ('K1 Управляющее напряжение', 'K1 Control voltage'), ''), ('Di_B9', ('B9 Ограждение закрыто', 'B9 Guard closed'), ''), ('Di_B1', ('B1 Зажим впереди', 'B1 Clamp forward'), ''), ('Di_B2', ('B2 Ползун сзади', 'B2 Ram back'), ''),
    ('Di_S3', ('S3 Наладка', 'S3 Setup'), ('Провод заведён, программа не читает — пример находки.', 'Wired but not read - an example of a finding.'))])]
IO += [dict(word='Y0', ch=0, out=True, sym='Do_Q1', tag='Q1', text=('Q1 Зажим', 'Q1 Clamp')), dict(word='Y0', ch=1, out=True, sym='Do_Q2', tag='Q2', text=('Q2 Ползун', 'Q2 Ram'))]
MECH = [dict(text=('Зажим', 'Clamp'), fwd='Q1', sensor_fwd='B1', info=('Пружина возвращает назад.', 'Spring return.')), dict(text=('Ползун', 'Ram'), fwd='Q2', sensor_back='B2')]
EX_LEAD = ('Панель читает и пишет память ПЛК по Ethernet.', 'The panel reads and writes the PLC memory over Ethernet.')
EX_BLOCKS = [dict(key='cmd', text=('Команды', 'Commands'), addr='M100…M102', info=('Панель ставит бит, ПЛК выполняет и сбрасывает.', 'The panel sets a bit, the PLC executes and resets it.')),
             dict(key='set', text=('Уставки', 'Setpoints'), addr='D100…D200', retain=True), dict(key='st', text=('Состояние', 'Status'), addr='D300…D302')]
EXCHANGE = [dict(name='CmdStart', block='cmd', dir='in', text=('Пуск', 'Start')), dict(name='CmdStop', block='cmd', dir='in', text=('Стоп', 'Stop')), dict(name='CmdAck', block='cmd', dir='in', text=('Квитировать', 'Acknowledge')),
            dict(name='HmiLife', block='set', dir='in', text=('Счётчик «жизни» панели', 'Panel heartbeat')), dict(name='SetPressT', block='set', dir='in', text=('Время прессования', 'Press time'), unit='0,1 с', lo=1, hi=100),
            dict(name='StepNo', block='st', dir='out', text=('Шаг цикла', 'Cycle step')), dict(name='AlmNo', block='st', dir='out', text=('Номер аварии', 'Alarm number')), dict(name='Parts', block='st', dir='out', text=('Сделано деталей', 'Parts made'))]
ALARMS = [dict(n=1, text=('Нет связи с панелью', 'No panel link'), prio=1, by=['Alarms']), dict(n=2, text=('Шаг не закончился вовремя', 'Step time-out'), prio=2, by=['Alarms'])]
ALARM_NOTE = ('Авария держится до квитирования.', 'An alarm stays until acknowledged.')
TABLES = {'q': dict(text=('Проверить на станке', 'Check on the machine'), head=[('Вопрос', 'Question')], rows=[[('Какое давление у зажима?', 'What is the clamp pressure?')]])}
FINDINGS = [dict(text=('Переключатель S3 заведён на X0.6, но программа его не читает.', 'Switch S3 is wired to X0.6 but the program does not read it.'), where='Safety')]
