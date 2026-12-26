"""
Base Agent Cluster class.
Defines the standard workflow: Generate → QC → Produce → QC
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime
import time
import uuid


class StepType(Enum):
    """Cluster step types following the A→AA→B→BB pattern."""
    DRAFT_GENERATE = "A"       # 初稿生成
    DRAFT_QC = "AA"            # 初稿质检
    PRODUCTION = "B"           # 生产稿生成
    PRODUCTION_QC = "BB"       # 生产稿质检


class StepStatus(Enum):
    """Step execution status."""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class ClusterStepLog:
    """Log entry for a single step in the cluster workflow."""
    step_type: StepType
    step_name: str
    status: StepStatus
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_ms: float = 0.0
    input_summary: Dict[str, Any] = field(default_factory=dict)
    output_summary: Dict[str, Any] = field(default_factory=dict)
    qc_result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "step_type": self.step_type.value,
            "step_name": self.step_name,
            "status": self.status.value,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_ms": self.duration_ms,
            "input_summary": self.input_summary,
            "output_summary": self.output_summary,
            "qc_result": self.qc_result,
            "error_message": self.error_message,
        }


@dataclass
class ClusterResult:
    """Result of a cluster execution."""
    cluster_name: str
    cluster_id: str
    success: bool
    final_output: Dict[str, Any]
    step_logs: List[ClusterStepLog]
    total_duration_ms: float
    start_time: datetime
    end_time: datetime
    error_message: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "cluster_name": self.cluster_name,
            "cluster_id": self.cluster_id,
            "success": self.success,
            "final_output": self.final_output,
            "step_logs": [log.to_dict() for log in self.step_logs],
            "total_duration_ms": self.total_duration_ms,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "error_message": self.error_message,
        }


class BaseAgentCluster(ABC):
    """
    Base class for all agent clusters.
    
    Each cluster follows the standard workflow:
    A (Draft Generate) → AA (Draft QC) → B (Production) → BB (Production QC)
    
    Subclasses must implement the four core methods:
    - draft_generate(): Generate initial draft
    - draft_qc(): Quality check the draft
    - production_generate(): Generate production version
    - production_qc(): Final quality check
    """
    
    def __init__(self, cluster_name: str, cluster_id: Optional[str] = None):
        """
        Initialize the cluster.
        
        Args:
            cluster_name: Human-readable name of the cluster
            cluster_id: Unique identifier (auto-generated if not provided)
        """
        self.cluster_name = cluster_name
        self.cluster_id = cluster_id or str(uuid.uuid4())
        self.step_logs: List[ClusterStepLog] = []
        
    def _log_step_start(self, step_type: StepType, step_name: str, input_summary: Dict[str, Any]) -> ClusterStepLog:
        """Log the start of a step."""
        log = ClusterStepLog(
            step_type=step_type,
            step_name=step_name,
            status=StepStatus.RUNNING,
            start_time=datetime.now(),
            input_summary=input_summary,
        )
        self.step_logs.append(log)
        return log
    
    def _log_step_end(
        self, 
        log: ClusterStepLog, 
        status: StepStatus, 
        output_summary: Dict[str, Any],
        qc_result: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None
    ):
        """Log the end of a step."""
        log.end_time = datetime.now()
        log.duration_ms = (log.end_time - log.start_time).total_seconds() * 1000
        log.status = status
        log.output_summary = output_summary
        log.qc_result = qc_result
        log.error_message = error_message
    
    @abstractmethod
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Step A: Generate initial draft.
        
        Args:
            input_data: Input data for draft generation
            
        Returns:
            Draft output dictionary
        """
        pass
    
    @abstractmethod
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Step AA: Quality check the draft.
        
        Args:
            draft_output: Output from draft_generate()
            
        Returns:
            QC result dictionary with score, passed, details, recommendations
        """
        pass
    
    @abstractmethod
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        Step B: Generate production version based on draft and QC feedback.
        
        Args:
            draft_output: Output from draft_generate()
            qc_feedback: Feedback from draft_qc()
            
        Returns:
            Production output dictionary
        """
        pass
    
    @abstractmethod
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Step BB: Final quality check on production output.
        
        Args:
            production_output: Output from production_generate()
            
        Returns:
            QC result dictionary with score, passed, details, recommendations
        """
        pass
    
    def _summarize_input(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a summary of input data for logging."""
        summary = {}
        for key, value in input_data.items():
            if isinstance(value, str):
                summary[key] = value[:100] + "..." if len(value) > 100 else value
            elif isinstance(value, dict):
                summary[key] = f"<dict with {len(value)} keys>"
            elif isinstance(value, list):
                summary[key] = f"<list with {len(value)} items>"
            else:
                summary[key] = str(value)[:50]
        return summary
    
    def _summarize_output(self, output_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a summary of output data for logging."""
        return self._summarize_input(output_data)
    
    async def run(self, input_data: Dict[str, Any]) -> ClusterResult:
        """
        Execute the full cluster workflow: A → AA → B → BB
        
        Args:
            input_data: Input data for the cluster
            
        Returns:
            ClusterResult containing final output and step logs
        """
        self.step_logs = []  # Reset logs
        start_time = datetime.now()
        run_start = time.time()
        
        final_output = {}
        error_message = None
        success = True
        
        try:
            # Step A: Draft Generate
            log_a = self._log_step_start(
                StepType.DRAFT_GENERATE, 
                f"{self.cluster_name} - 初稿生成",
                self._summarize_input(input_data)
            )
            try:
                draft_output = await self.draft_generate(input_data)
                self._log_step_end(log_a, StepStatus.SUCCESS, self._summarize_output(draft_output))
            except Exception as e:
                self._log_step_end(log_a, StepStatus.FAILED, {}, error_message=str(e))
                raise
            
            # Step AA: Draft QC
            log_aa = self._log_step_start(
                StepType.DRAFT_QC,
                f"{self.cluster_name} - 初稿质检",
                {"draft_keys": list(draft_output.keys())}
            )
            try:
                draft_qc_result = await self.draft_qc(draft_output)
                self._log_step_end(
                    log_aa, 
                    StepStatus.SUCCESS if draft_qc_result.get("passed") else StepStatus.FAILED,
                    {"qc_score": draft_qc_result.get("score", 0)},
                    qc_result=draft_qc_result
                )
                
                # If QC fails critically, we might still continue but log the issue
                if not draft_qc_result.get("passed"):
                    # In strict mode, we could raise here
                    pass
                    
            except Exception as e:
                self._log_step_end(log_aa, StepStatus.FAILED, {}, error_message=str(e))
                raise
            
            # Step B: Production Generate
            log_b = self._log_step_start(
                StepType.PRODUCTION,
                f"{self.cluster_name} - 生产稿生成",
                {"draft_keys": list(draft_output.keys()), "has_qc_feedback": bool(draft_qc_result)}
            )
            try:
                production_output = await self.production_generate(draft_output, draft_qc_result)
                self._log_step_end(log_b, StepStatus.SUCCESS, self._summarize_output(production_output))
            except Exception as e:
                self._log_step_end(log_b, StepStatus.FAILED, {}, error_message=str(e))
                raise
            
            # Step BB: Production QC
            log_bb = self._log_step_start(
                StepType.PRODUCTION_QC,
                f"{self.cluster_name} - 生产稿质检",
                {"production_keys": list(production_output.keys())}
            )
            try:
                production_qc_result = await self.production_qc(production_output)
                self._log_step_end(
                    log_bb,
                    StepStatus.SUCCESS if production_qc_result.get("passed") else StepStatus.FAILED,
                    {"qc_score": production_qc_result.get("score", 0)},
                    qc_result=production_qc_result
                )
            except Exception as e:
                self._log_step_end(log_bb, StepStatus.FAILED, {}, error_message=str(e))
                raise
            
            # Prepare final output
            final_output = {
                "production_output": production_output,
                "draft_output": draft_output,
                "draft_qc": draft_qc_result,
                "production_qc": production_qc_result,
            }
            
            success = production_qc_result.get("passed", False)
            
        except Exception as e:
            error_message = str(e)
            success = False
        
        end_time = datetime.now()
        total_duration_ms = (time.time() - run_start) * 1000
        
        return ClusterResult(
            cluster_name=self.cluster_name,
            cluster_id=self.cluster_id,
            success=success,
            final_output=final_output,
            step_logs=self.step_logs,
            total_duration_ms=total_duration_ms,
            start_time=start_time,
            end_time=end_time,
            error_message=error_message,
        )
    
    def get_cluster_info(self) -> Dict[str, Any]:
        """Get cluster metadata."""
        return {
            "cluster_name": self.cluster_name,
            "cluster_id": self.cluster_id,
            "workflow": ["A (Draft)", "AA (Draft QC)", "B (Production)", "BB (Production QC)"],
        }
