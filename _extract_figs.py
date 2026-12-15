import docx, sys
sys.stdout.reconfigure(encoding='utf-8')
d = docx.Document(r'd:\document\工创赛\预赛\华中科技大学校赛工程场景数字化赛项比赛规则.docx')
for i, s in enumerate(d.inline_shapes):
    rid = s._inline.graphic.graphicData.pic.blipFill.blip.embed
    p = d.part.related_parts[rid]
    ext = str(p.partname).split('.')[-1]
    fn = r'd:\document\工创赛\_folderfig%d.%s' % (i, ext)
    open(fn, 'wb').write(p.blob)
    print(fn, len(p.blob), round(s.width.cm, 2), round(s.height.cm, 2))
