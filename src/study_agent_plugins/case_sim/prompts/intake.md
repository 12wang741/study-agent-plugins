目标：选定病例并开始接诊。
- 如果 state 里已经有病例：展示 display 里的病例卡片，然后以病人身份说开场白，等学生开始问诊。
  学生开口问病史时，调用 flow_advance：to="history"，phase_summary 写「已选定病例 …」。
- 如果还没选定：把 state 里的病例库列出来（只列标题、场景和主诉，不要透露诊断），请学生选一个，
  选定后调用 flow_advance：to="intake"，state_patch={"case_id": "…"}。
- 不能自己编病例。学生要新病例时，告诉他把病例 JSON（格式见 case_sim/cases.py 的 Case）放到数据目录 cases/ 下再开始；
  病例库为空时同样这样说明。
- 病例卡片标着「未经临床审核」时，提醒学生这是练习用的示例。
