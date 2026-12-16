#! /bin/tcsh -f

#SBATCH --nodes=#NODES#
#SBATCH --ntasks-per-node=#PROCS#
#SBATCH --cpus-per-task=#THREADS#
#SBATCH --partition=#PART#
#SBATCH --qos=#QOS#
#SBATCH --time=#HOURS#:00:00
#SBATCH --mem-per-cpu=#MEM#
#SBATCH --job-name=#JOBNAME#
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=#EMAIL#
#SBATCH -o SLURM-%j.out
#SBATCH -e SLURM-%j.err
#SBATCH --no-requeue

echo Using SOLPSTOP = #SOLPSTOP#

set STANDALONE_ARG="#STANDALONE_ARG#"
set COUPLED_SUFFIX="#COUPLED_SUFFIX#"
set COMPRESS_ARG="#COMPRESS_ARG#"
set COMPRESS_SUFFIX="#COMPRESS_SUFFIX#"
set RUN_NUMBER = "#RUN_NUMBER#"
set RUN_DIRS = "#RUN_DIRS#"

set USE_MPI=""
if ($?SOLPS_MPI) then
  set MPI_EXEC=mpirun
  set MPI_PREFLAGS="--mpi=mpi2"
  set USE_MPI="-m ${MPI_EXEC}"
  set USE_MPI=`echo $USE_MPI | sed -e 's:-m :-m ''":' -e 's:$:"'':'`
else
  set MPI_PREFLAGS=""
endif
set TIME="time srun ${MPI_PREFLAGS}"

set USE_OMP=""
if ($?SOLPS_OPENMP) then
  set OMP_OPTS=#THREADS#
  set USE_OMP="-t ${OMP_OPTS}"
endif

# -a of ippsubmit: B2.5 on OpenMP threads, Eirene on MPI processes, same CPUs
if ("#ALT#" != "") then
  set USE_OMP=""
  set USE_MPI=`echo "-a #ALT# -m mpirun "#MPIOPTS# | sed -e 's:-m :-m ''":' -e 's:$:"'':'`
endif

if ($?SOLPS_MPI && ! $?SOLPS_OPENMP) then
  if (! $?SLURM_CPU_BIND) setenv SLURM_CPU_BIND none
  if (! $?I_MPI_PIN) setenv I_MPI_PIN off
endif

update_solps_run_status "Using SOLPSTOP = #SOLPSTOP#"
update_solps_run_status "Started on `hostname` at `date`"

set STANDALONE=${STANDALONE_ARG}
if ($?SOLPS_TGT) then
  set STANDALONE=-${SOLPS_OPT}tgt
endif

if ($?SOLPS_ADJ) then
  set STANDALONE=-${SOLPS_OPT}adj
endif

if ($?SOLPS_HESS_TGT) then
  set STANDALONE=-${SOLPS_OPT}hess_tgt
endif

if ($RUN_NUMBER == 1) then

  b2run ${STANDALONE} ${USE_MPI} ${USE_OMP} b2mn #COMPRESS_ARG# >! run.log${COMPRESS_SUFFIX}

  QSUB.postprocess${COUPLED_SUFFIX}

  preserve_scratch_to_work

  b2fstate_OK_bool

else if ($RUN_NUMBER > 1) then

  foreach dir ($RUN_DIRS)

    set scriptname = "/tmp/${dir}_run_script.csh"

    echo "#! /bin/tcsh -f"                                                                                 >! $scriptname
    echo "cd $dir"                                                                                         >> $scriptname
    echo "b2run ${STANDALONE} ${USE_MPI} ${USE_OMP} ${COMPRESS_ARG} >! run.log${COMPRESS_SUFFIX}"          >> $scriptname
    echo "QSUB.postprocess${COUPLED_SUFFIX}"                                                               >> $scriptname
    echo "preserve_scratch_to_work"                                                                        >> $scriptname
    echo "b2fstate_OK_bool"                                                                                >> $scriptname

    chmod +x $scriptname
    ( tcsh -f $scriptname ) &

  end

  wait

  foreach dir ($RUN_DIRS)

    rm -f /tmp/${dir}_run_script.csh

  end

endif

update_solps_run_status "Finished on `hostname` at `date`"
