"""
Word Comment 批注构建器 (CommentBuilder)

负责构造 Word Comment 所需的 XML 元素和文件：
- commentRangeStart / commentRangeEnd / commentReference (document.xml)
- comments.xml (批注内容)
- people.xml (批注人信息)
"""

from datetime import datetime
from lxml import etree
from typing import List, Dict


# Word XML 命名空间常量
NAMESPACES = {
    'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'w14': 'http://schemas.microsoft.com/office/word/2010/wordml',
    'w15': 'http://schemas.microsoft.com/office/word/2012/wordml',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}

W = NAMESPACES['w']
R = NAMESPACES['r']


class CommentBuilder:
    """Word Comment 构建器"""

    def __init__(self, author: str = "标书评审系统"):
        self.author = author
        self._comment_id_counter = 0
        self.comments: List[Dict] = []  # 存储所有批注数据

    def next_id(self) -> int:
        """分配下一个 comment id (从 0 递增)"""
        cid = self._comment_id_counter
        self._comment_id_counter += 1
        return cid

    def add_comment(self, comment_id: int, text: str) -> None:
        """添加一条批注"""
        self.comments.append({
            'id': comment_id,
            'author': self.author,
            'date': datetime.now().isoformat(),
            'text': text
        })

    def create_comment_elements(self, comment_id: int):
        """
        创建 Comment 三元素 (用于插入 document.xml)

        Returns:
            (range_start, range_end, reference) 三元组
        """
        # commentRangeStart
        range_start = etree.Element(f'{{{W}}}commentRangeStart')
        range_start.set(f'{{{W}}}id', str(comment_id))

        # commentRangeEnd
        range_end = etree.Element(f'{{{W}}}commentRangeEnd')
        range_end.set(f'{{{W}}}id', str(comment_id))

        # commentReference (包裹在 w:r 中)
        run = etree.Element(f'{{{W}}}r')
        rpr = etree.SubElement(run, f'{{{W}}}rPr')
        rstyle = etree.SubElement(rpr, f'{{{W}}}rStyle')
        rstyle.set(f'{{{W}}}val', 'CommentReference')

        reference = etree.SubElement(run, f'{{{W}}}commentReference')
        reference.set(f'{{{W}}}id', str(comment_id))

        return range_start, range_end, run

    def build_comments_xml(self) -> str:
        """生成 comments.xml 内容"""
        comments = etree.Element(f'{{{W}}}comments', nsmap={'w': W, 'r': R})

        for c in self.comments:
            comment = etree.SubElement(comments, f'{{{W}}}comment')
            comment.set(f'{{{W}}}id', str(c['id']))
            comment.set(f'{{{W}}}author', c['author'])
            comment.set(f'{{{W}}}date', c['date'])

            # 批注文本段落
            para = etree.SubElement(comment, f'{{{W}}}p')
            run = etree.SubElement(para, f'{{{W}}}r')
            text = etree.SubElement(run, f'{{{W}}}t')
            text.text = c['text']

        return etree.tostring(
            comments,
            xml_declaration=True,
            encoding='UTF-8',
            standalone=True
        ).decode('utf-8')

    def build_people_xml(self) -> str:
        """生成 people.xml 内容"""
        people = etree.Element(
            f'{{{W}}}people',
            nsmap={'w': W, 'w14': NAMESPACES['w14'], 'w15': NAMESPACES['w15']}
        )

        person = etree.SubElement(people, f'{{{W}}}person')
        person.set(f'{{{W}}}author', self.author)

        return etree.tostring(
            people,
            xml_declaration=True,
            encoding='UTF-8',
            standalone=True
        ).decode('utf-8')
