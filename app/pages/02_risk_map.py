from app.common import title,current_data_mode
from app.ui.budget_workbench import render_workspace

title("气象任务工作台", "设置整程风险预算，比较沿途气象与任务方案，查看路线调整原因", compact=True)
render_workspace(current_data_mode())
