# Spec Delta

## ADDED Requirements

### Requirement: 学习偏好里的背词难度

系统 SHALL 在学习偏好里保存「背词难度」，取值为 `hard`（难）、`medium`（中）、`easy`（易）之一，默认 `easy`。读取学习偏好时返回这个值；保存时可以只传背词难度，其他偏好保持原值。传入的值不在三个取值之内时，请求不保存任何内容，并按现有约定返回错误。

#### Scenario: 默认值
- **WHEN** 使用者从未设置过背词难度，读取学习偏好
- **THEN** 返回 `easy`

#### Scenario: 保存
- **WHEN** 使用者把背词难度保存为 `medium`
- **THEN** 之后读取学习偏好返回 `medium`，其他偏好不变

#### Scenario: 只修改难度
- **WHEN** 使用者只提交背词难度，不提交其他偏好
- **THEN** 其他偏好保持原值

#### Scenario: 取值不合法
- **WHEN** 提交的背词难度是 `impossible`
- **THEN** 请求返回错误，已保存的难度不变
