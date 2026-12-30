# Spec Delta

## Purpose

知识图谱里点中一个词时，显示它和词库里其他词的词根词缀关系。

## MODIFIED Requirements

### Requirement: 展示词库里的全部单词

系统 SHALL 以节点表示词库里的全部单词，SHALL 按所属词书分组摆放，SHALL 用不同的外观区分学过和没学过的词。没有选中任何词时，系统 SHALL NOT 显示连线；选中一个词时，系统 SHALL 按「点中单词时显示关系」的要求显示连线。

#### Scenario: 打开图谱
- **WHEN** 使用者打开知识图谱
- **THEN** 看到词库里的全部单词，按词书分组摆放，组名标在组的上方，没有连线

#### Scenario: 学过的词
- **WHEN** 使用者背过 abandon
- **THEN** 图中 abandon 节点和没学过的词外观不同

#### Scenario: 缩小时不显示文字
- **WHEN** 使用者把图缩小到 60% 以下
- **THEN** 只看到点，看不到单词文字

## ADDED Requirements

### Requirement: 点中单词时显示关系

系统 SHALL 在使用者点中一个词时，读取这个词的关系，并从这个词向词库里和它有派生、同前缀、同词源词根关系的词画出连线。相连的词 SHALL 保持醒目，其余的词 SHALL 淡化。

#### Scenario: 有派生关系的词
- **WHEN** 使用者点中 sensor，并且词库里有 sense
- **THEN** sensor 和 sense 之间画出一条「派生」连线，详情里写明 sensor 由 sense 加后缀 or 派生而来

#### Scenario: 同前缀的词
- **WHEN** 使用者点中 interact
- **THEN** 词库里同样带前缀 inter- 的词和 interact 之间画出「同前缀」连线

#### Scenario: 同词源词根的连线默认不显示
- **WHEN** 使用者没有勾选「显示同词源词根的连线」，并且点中一个只有同词源词根关系的词
- **THEN** 不画连线，详情里写「没有找到相关的词」

#### Scenario: 勾选后显示同词源词根的连线
- **WHEN** 使用者勾选「显示同词源词根的连线」
- **THEN** 当前选中的词向同词源词根的词画出连线，详情里列出这些词；取消勾选后连线和列表消失

#### Scenario: 取消选中
- **WHEN** 使用者点画布的空白处
- **THEN** 连线消失，所有词恢复原来的样子

#### Scenario: 顺着连线看下一个词
- **WHEN** 使用者在详情里点一个相连的词
- **THEN** 这个词被选中，连线换成它的关系

#### Scenario: 没有任何关系的词
- **WHEN** 使用者点中的词在数据库里没有任何关系
- **THEN** 不画连线，详情里写「没有找到相关的词」

#### Scenario: 关系太多
- **WHEN** 某一种类型的相连词超过 30 个
- **THEN** 只画出排序靠前的 30 个，详情里注明还有多少个没有列出

### Requirement: 注明关系数据的来源

系统 SHALL 在知识图谱页面上注明关系数据来自 MorphyNet 和 Wiktionary。

#### Scenario: 查看来源
- **WHEN** 使用者打开知识图谱
- **THEN** 能在页面上看到 MorphyNet 和 Wiktionary 的名字

### Requirement: 导入词根词缀关系

系统 SHALL 提供命令行方式抓取 Wiktionary 的构词分类，SHALL 提供命令行方式把 MorphyNet 和抓取结果导入数据库。重复导入 SHALL 得到相同的结果（以同一份文件为准）。导入 SHALL 跳过屈折变化形成的派生关系。

#### Scenario: 重复导入
- **WHEN** 使用同一份文件执行两次导入
- **THEN** `word_relation` 表里的行数和内容不变

#### Scenario: 屈折变化被跳过
- **WHEN** MorphyNet 的文件里有一条「sensors 由 sensor 加后缀 s 派生」的记录
- **THEN** 这条记录不被导入
