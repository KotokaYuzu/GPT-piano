"""FreePiano's shipped freepiano.map, neutral C / octave 0 (not web keys)."""
import tkinter as tk

ROWS = (
    (('~','1','2','3','4','5','6','7','8','9','0','-','=','⌫'), (71,72,74,76,77,79,81,83,84,86,88,89,91,93)),
    (('Tab','Q','W','E','R','T','Y','U','I','O','P','[',']','\\'), (59,60,62,64,65,67,69,71,72,74,76,77,79,81)),
    (('Caps','A','S','D','F','G','H','J','K','L',';',"'",'Enter'), (47,48,50,52,53,55,57,59,60,62,64,65,67)),
    (('Shift','Z','X','C','V','B','N','M',',','.','/','RShift'), (35,36,38,40,41,43,45,47,48,50,52,53)),
)
MANUAL_KEYS = {}
for row, pitches in ROWS:
    for key, pitch in zip(row, pitches):
        MANUAL_KEYS.setdefault(pitch, key)
# Prefer QWERTY row for middle C, rather than duplicates on lower rows.
MANUAL_KEYS.update(dict(zip(ROWS[1][1], ROWS[1][0])))

# The shipped map's input-channel-1 keys; actual duplicate registers retained.
AUXILIARY = (
    (('Insert',89),('Home',91),('PgUp',93)),
    (('Delete',84),('End',86),('PgDn',88)),
    (('↑',53),('←',48),('↓',50),('→',52)),
    (('NumLock',77),('Num /',79),('Num *',81),('Num -',83)),
    (('Num 7',71),('Num 8',72),('Num 9',74),('Num +',76)),
    (('Num 4',65),('Num 5',67),('Num 6',69)),
    (('Num 1',60),('Num 2',62),('Num 3',64),('Num Enter',59)),
    (('Num 0',55),('Num .',57)),
)


class KeyboardMapCanvas(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, background='#24282e', height=218, highlightthickness=0)
        self.active = set()
        self.mapping = {}
        self.key_items = {}
        self.piano_items = {}
        self.bind('<Configure>', lambda _: self.draw())

    def set_mapping(self, mapping):
        self.mapping = {key:pitch for pitch,key in mapping.items()}
        self.draw()

    def set_active(self, midis=()):
        active = set(midis)
        changed = self.active ^ active
        self.active = active
        # Key activity only changes fills; preserve canvas geometry and text.
        for pitch in changed:
            for item in self.key_items.get(pitch, ()):
                self.itemconfigure(item, fill='#455e95' if pitch in active else '#3a414b')
            for item, black in self.piano_items.get(pitch, ()):
                self.itemconfigure(item, fill=('#ad5264' if black else '#ccd9f3') if pitch in active
                                   else ('#1f252b' if black else '#f9fafb'))
        self.delete('outside-notes')
        self.draw_outside_notes()

    def draw_outside_notes(self):
        from .music import note_name
        outside = sorted(p for p in self.active if not 48 <= p <= 84)
        if outside:
            self.create_text(self.winfo_width()-12,200,anchor='e',text='范围外发声：'+', '.join(map(note_name,outside)),
                             fill='#dba0ab',font=('Microsoft YaHei UI',8),tags='outside-notes')

    def draw(self):
        from .music import note_name
        self.delete('all')
        self.key_items, self.piano_items = {}, {}
        w = self.winfo_width()
        if w < 10: return
        self.create_text(10,11,anchor='w',text='FreePiano 自动演奏键位 · 黑白键按本曲实际音高分配',fill='#b8c2ce',font=('Microsoft YaHei UI',9))
        unit = (w-16)/14
        for r,(keys,pitches) in enumerate(ROWS):
            for i,(key,pitch) in enumerate(zip(keys,pitches)):
                x,y = 8+i*unit,24+r*29
                assigned=self.mapping.get(key)
                item = self.create_rectangle(x+1,y,x+unit-2,y+26,fill='#455e95' if assigned in self.active and assigned is not None else '#3a414b',outline='#656e7b')
                if assigned is not None:
                    self.key_items.setdefault(assigned, []).append(item)
                self.create_text(x+unit/2,y+8,text=key,fill='#f4f6f9',font=('Microsoft YaHei UI',8,'bold'))
                self.create_text(x+unit/2,y+20,text=note_name(assigned) if assigned is not None else '',fill='#b7c1cd',font=('Microsoft YaHei UI',7))
        # The extra ordinary key covers Avid's 48th distinct pitch.
        x, y = 8+12*unit, 24+3*29
        assigned = self.mapping.get('Space')
        item = self.create_rectangle(x+1,y,x+2*unit-2,y+26,fill='#455e95' if assigned in self.active and assigned is not None else '#3a414b',outline='#656e7b')
        if assigned is not None:
            self.key_items.setdefault(assigned, []).append(item)
        self.create_text(x+unit,y+8,text='Space',fill='#f4f6f9',font=('Microsoft YaHei UI',8,'bold'))
        self.create_text(x+unit,y+20,text=note_name(assigned) if assigned is not None else '',fill='#b7c1cd',font=('Microsoft YaHei UI',7))
        self.create_rectangle(0,139,w,218,fill='#191d22',outline='')
        whites = [p for p in range(48,85) if p%12 not in (1,3,6,8,10)]
        unit = (w-16)/len(whites)
        for i,pitch in enumerate(whites):
            x=8+i*unit
            item = self.create_rectangle(x,146,x+unit,207,fill='#ccd9f3' if pitch in self.active else '#f9fafb',outline='#bac4cc')
            self.piano_items.setdefault(pitch, []).append((item, False))
            if pitch%12 == 0:
                self.create_text(x+unit/2,199,text=note_name(pitch),fill='#7d8892',font=('Microsoft YaHei UI',7))
        for pitch in range(48,85):
            if pitch%12 in (1,3,6,8,10):
                x=8+sum(p<pitch for p in whites)*unit
                item = self.create_rectangle(x-.30*unit,146,x+.30*unit,182,fill='#ad5264' if pitch in self.active else '#1f252b',outline='')
                self.piano_items.setdefault(pitch, []).append((item, True))
        self.draw_outside_notes()
