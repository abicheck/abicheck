# Callback direction

Run `python -m abiforge.run.callback_boundary OUT --driver gcc` or use
Clang. A frozen executable loads each provider and passes a callback table.
The unchanged forward entry point returns 73. Its old assembly callback
observes the context and both aggregate words as 1,2,3 before the edit.
An inserted argument changes that sequence to 9,1,2. This witnesses a
reverse-direction break with an intact entry call. The assembly probe only
reads integer registers and makes no assumption about pointer validity.
