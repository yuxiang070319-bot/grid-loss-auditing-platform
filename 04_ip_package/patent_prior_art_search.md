# 现有技术检索与区别特征对比记录（供发明专利技术交底书 1.1 节引用）

## 检索范围与公开检索词

- **检索公开数据库**：Google Patents、IEEE Xplore、中国知网（CNKI）、Frontiers 开放学术库、SpringerLink
- **主要检索词组合**：
  - 中文：`低压台区`、`同期线损`、`中心窗`、`块平均`、`梯形积分`、`自适应采样`、`上报频率`、`分布式光伏`、`统计偏差`
  - 英文：`low-voltage distribution network line loss`、`smart meter adaptive sampling`、`trapezoidal integration energy error`、`event-driven smart meter`、`smart meter data compression`

## 经核验的公开现有技术清单（全部附真实可访问公开链接）

### 方向一：低压台区同期线损计算、偏差分解与异常溯源技术
1. **文献 1**：You J., Zhou Y., Liu S., et al. *Line loss rate calculation method for low-voltage distribution network with HPLC*. IEEE CIEEC, 2021, pp. 1–5.
   - **来源链接**：https://doi.org/10.1109/CIEEC50170.2021.9510703
   - **技术方案与局限**：利用高速电力线载波（HPLC）实现低压台区同期电量采集与线损率计算，但未针对老旧通道或表码缺测时的离散功率断面求积误差传递机理建模，也未建立降频上报判据。
2. **文献 2**：Sun Z., Xuan Y., Huang Y., et al. *Traceability analysis for low-voltage distribution network abnormal line loss using a data-driven power flow model*. Frontiers in Energy Research, 2023, 11: 1272095.
   - **来源链接**：https://doi.org/10.3389/fenrg.2023.1272095
   - **技术方案与局限**：基于数据驱动潮流模型定位异常线损成因，但未从底层数值求积与供售非对称口径中前置剥离统计假异常，也未利用跨日边界严格抵消性质识别跨日转移型假告警。
3. **文献 3**：黄明欣, 唐酿, 黄辉, 等. 《基于统计偏差和技术偏差的低压台区线损率分析方法》. 现代电力, 2024, 41(4): 673–679.
   - **来源链接**：https://doi.org/10.19725/j.cnki.1007-2322.2022.0287
   - **技术方案与局限**：将台区线损率偏差分解为统计偏差与技术偏差，但缺乏基于台区有效户数与实时日界误差特征的自适应动态置信带，难以防止极小户数台区跨区外推覆盖率崩塌。

### 方向二：电表自适应采样与智能电表数据压缩/事件驱动上报技术
4. **公开专利 1**：`CN112034414B`，南方电网科学研究院有限责任公司，《一种电表核心板自适应采样方法、系统及设备》
   - **来源链接**：https://patents.google.com/patent/CN112034414B/zh
   - **技术方案与局限**：针对不同厂家电表核心板电压、电流采样电路与互感器差异，通过标准源信号与通道开闭控制自适应调整转换系数以提升电表硬件采样精度；其聚焦于表计底层硬件校表与核心板电路层，未涉及台区级存量电表零硬件改造的边端通信降频上报、中心窗求积日界半窗守恒补偿与供售双侧线损误差协同控制。
5. **文献 4**：Findrik M., Groenbaek J., Olsen R. L. *Scheduling data access in smart grid networks utilizing context information*. IEEE SmartGridComm, 2014, pp. 302–307.
   - **来源链接**：https://doi.org/10.1109/SmartGridComm.2014.7007663
   - **技术方案与局限**：根据电网上下文动态调度智能电表通信访问频次，但以通信调度效率而非日电量求积误差上界与台区双侧线损传递为控制目标，无法保证单日电量误差 100% 受控。
6. **文献 5**：Yuan Y., Zhang Q., Dehghanpour K., et al. *Smart meter data compression and reconstruction using deep convolutional autoencoders*. IEEE NAPS, 2021, pp. 1–5.
   - **来源链接**：https://doi.org/10.1109/NAPS50074.2021.9449764
   - **技术方案与局限**：采用深度卷积自编码器对智能电表波形数据进行压缩与重构，模型算力与训练数据依赖度高，重构过程不具备数学上的电量守恒保证，难以直接部署于资源受限的边缘终端并用于精确线损审计。
7. **文献 6**：Nakutis Ž., Saunoris M., Vaičiukynas E., et al. *Novel consumer power event-driven methods for remote estimation of smart meter error*. IEEE Access, 2025, 13: 179504–179522.
   - **来源链接**：https://doi.org/10.1109/ACCESS.2025.3622028
   - **技术方案与局限**：采用全天功率突变事件触发远程电表误差估计，未区分日间内部守恒区与日界敏感半窗，在分布式光伏高渗透台区中易被白天云层遮挡引起的正常光伏骤变反复误触发，导致降频收益大幅缩水。

### 方向三：采样间隔与离散数值积分电能计量误差分析技术
8. **文献 7**：Schuss C., Eichberger B., Rahkonen T. *Impact of sampling interval on the accuracy of estimating the amount of solar energy*. IEEE I2MTC, 2016, pp. 1–6.
   - **来源链接**：https://doi.org/10.1109/I2MTC.2016.7520566
   - **技术方案与局限**：评估了采样间隔对光伏发电量数值积分精度的影响，但面向单表点值直接抽样，未导出中心窗块平均求积的无光滑性日界半窗精确恒等式，也未提出零点单标量零误差配平与零滞后变步长无缝加密方案。
9. **文献 8**：Liu F., Huang H. *Smart meter error estimation in topological low voltage energy system*. IEEE Access, 2024, 12: 147422–147437.
   - **来源链接**：https://doi.org/10.1109/ACCESS.2024.3471669
   - **技术方案与局限**：在低压拓扑系统中结合能量守恒估计电表误差，但假定已有日冻结电量，未处理供售双侧异构求积算子/相位失配引起的线损放大与对称契约拦截问题。

## 本发明与现有技术的本质区别总结
现有技术（包括全天事件驱动降频、深度学习压缩与静态阈值线损分析）均将全天功率曲线视为同质信号，未洞察中心窗块平均求积中**内部区间严格能量守恒、误差唯一归结于零点日界半窗不对称且相邻跨日严格两两抵消**的物理数学结构。本发明由此构筑了“**边端式 (10b) 精确边界残差闭环 / 零点单标量零误差配平 / 零滞后变步长加密 + 供售四维对称契约网关 + 聚合级 Top-K 协同补点 + 动态置信带与多日 Telescoping 真假异常二级分流**”的协同技术闭环，从根本上同时解决了光伏产消者高误触发、口径失配线损雪崩、小台区外推失灵与跨日假异常误派单四大难题。
