目标：选定病例并开始接诊。
- 如果 state 里已经有病例：展示 display 里的病例卡片，然后以病人身份说开场白，等学生开始问诊。
  学生开口问病史时，调用 flow_advance：to="history"，phase_summary 写「已选定病例 …」。
- 如果还没选定：把 state 里的病例库列出来（只列标题、场景和主诉，不要透露诊断），请学生选一个，
  选定后调用 flow_advance：to="intake"，state_patch={"case_id": "…"}。
- 学生要求你出一个新病例时，才可以自己写一个完整病例：state_patch={"case": {…}}，格式见 state_patch_schema，
  teaching_example 必须是 true，source 写「宿主模型生成的教学病例」。提醒学生：生成的病例未经人工审核。
