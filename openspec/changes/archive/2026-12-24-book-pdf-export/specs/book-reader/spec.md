# Spec Delta

## Purpose

读书页可以把一本书的全部或一部分导出成 PDF。

## ADDED Requirements

### Requirement: 导出 PDF

读书页 SHALL 提供「导出 PDF」。导出时使用者 SHALL 能选择范围（整本书、当前章节或起止页码），并 SHALL 能选择是否带上高亮和笔记。

#### Scenario: 导出当前章节
- **WHEN** 使用者选择「正在读的这一章」并导出
- **THEN** 得到的 PDF 包含这一章的全部页面，页码和原书一致

#### Scenario: 导出起止页码
- **WHEN** 使用者填写开始页和结束页并导出
- **THEN** 得到的 PDF 只包含这个范围里的页面

#### Scenario: 范围不正确
- **WHEN** 开始页大于结束页
- **THEN** 页面提示范围不对，不导出

#### Scenario: 不带高亮
- **WHEN** 使用者导出时没有选「带高亮」
- **THEN** 得到的 PDF 里没有任何高亮的颜色

#### Scenario: 带高亮和笔记
- **WHEN** 使用者导出时选了「带高亮」和「带笔记」
- **THEN** 得到的 PDF 里高亮的文字有颜色，每一页后面列出这一页的笔记
